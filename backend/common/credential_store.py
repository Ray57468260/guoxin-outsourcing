import os
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

from django.conf import settings


SECRET_FIELDS = {"session_id", "user_info", "api_key"}
ENV_FIELDS = (
    ("oa", "base_url", "OA_BASE_URL"),
    ("oa", "session_id", "OA_ASP_NET_SESSION_ID"),
    ("oa", "user_info", "OA_USER_INFO"),
    ("deepseek", "api_key", "DEEPSEEK_API_KEY"),
    ("deepseek", "base_url", "DEEPSEEK_BASE_URL"),
    ("deepseek", "model", "DEEPSEEK_MODEL"),
)

_ENV_LOCK = RLock()
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ENV_ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=")


class CredentialStorageError(RuntimeError):
    pass


def environment_path():
    override = os.environ.get("GUOXIN_ENV_FILE", "").strip()
    return Path(override) if override else Path(settings.PROJECT_DIR) / "linux_env.sh"


def _merge_section(base, incoming):
    result = dict(base)
    if not isinstance(incoming, dict):
        return result
    for key in result:
        if key in incoming and incoming[key] is not None:
            result[key] = str(incoming[key] or "").strip()
    return result


def mask_secret(value, keep=4):
    value = str(value or "")
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:2]}{'*' * 8}{value[-keep:]}"


def effective_payload():
    """只读取启动脚本从 linux_env.sh 导入的进程环境变量。"""
    payload = {"oa": {}, "deepseek": {}}
    for section, key, env_name in ENV_FIELDS:
        payload[section][key] = os.getenv(env_name, "").strip()
    return payload


@dataclass(frozen=True)
class OAConfig:
    base_url: str
    session_id: str
    user_info: str

    @property
    def configured(self):
        return bool(self.base_url and self.session_id and self.user_info)


def get_oa_config():
    stored = effective_payload()["oa"]
    return OAConfig(
        base_url=stored["base_url"].rstrip("/"),
        session_id=stored["session_id"],
        user_info=stored["user_info"],
    )


def _persist_environment(values):
    for name, value in values.items():
        if not _ENV_NAME.fullmatch(name) or re.search(r"[\n\r\0]", value):
            raise ValueError("环境变量名称或内容无效，请勿包含换行符。")
    path = environment_path()
    temporary = None
    with _ENV_LOCK:
        try:
            lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
            kept = []
            for line in lines:
                assignment = _ENV_ASSIGNMENT.match(line)
                if not assignment or assignment.group(1) not in values:
                    kept.append(line)
            for name, value in values.items():
                rendered = "'" + value.replace("'", "'\\''") + "'"
                kept.append(f"export {name}={rendered}")
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                    prefix=path.name + ".", suffix=".tmp", delete=False) as output:
                temporary = Path(output.name)
                output.write("\n".join(kept).rstrip() + "\n")
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        except (OSError, UnicodeError):
            raise CredentialStorageError("无法保存 linux_env.sh，请检查文件和目录权限。") from None
        finally:
            if temporary:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass


def update_credentials(oa=None, deepseek=None, replace_empty_secrets=False):
    with _ENV_LOCK:
        payload = effective_payload()
        values = {}
        for section_name, incoming in (("oa", oa), ("deepseek", deepseek)):
            if not incoming:
                continue
            current = payload[section_name]
            merged = _merge_section(current, incoming)
            if not replace_empty_secrets:
                for key in SECRET_FIELDS:
                    if key in current and not str((incoming or {}).get(key) or "").strip():
                        merged[key] = current[key]
            if section_name == "deepseek":
                from .deepseek_credentials import is_allowed_model, normalize_model

                merged["model"] = normalize_model(merged["model"])
                if merged["model"] and not is_allowed_model(merged["model"]):
                    raise ValueError("不支持的 DeepSeek 模型，请选择官网当前模型 deepseek-flash 或 deepseek-v4-pro。")
            payload[section_name] = merged
            values.update({name: merged[key] for section, key, name in ENV_FIELDS if section == section_name})
        if values:
            _persist_environment(values)
            os.environ.update(values)

        return payload


def public_credentials():
    from .deepseek_credentials import get_deepseek_config
    from .deepseek_client import DeepSeekError

    oa_effective = get_oa_config()
    deepseek_effective = get_deepseek_config()
    model = deepseek_effective.model
    models, models_error = [], ""
    try:
        models = _selectable_models(model)
    except DeepSeekError as error:
        models_error = str(error)
    path = environment_path()
    try:
        display_path = str(path.relative_to(settings.PROJECT_DIR))
    except ValueError:
        display_path = str(path)
    return {
        "path": display_path.replace("\\", "/"),
        "encoding": "environment",
        "oa": {
            "configured": oa_effective.configured,
            "base_url": oa_effective.base_url,
            "session_id": mask_secret(oa_effective.session_id),
            "user_info": mask_secret(oa_effective.user_info),
            "session_id_set": bool(oa_effective.session_id),
            "user_info_set": bool(oa_effective.user_info),
        },
        "deepseek": {
            "configured": deepseek_effective.configured,
            "api_key": mask_secret(deepseek_effective.api_key),
            "api_key_set": bool(deepseek_effective.api_key),
            "model": model,
            "models": models,
            "models_error": models_error,
            "base_url": deepseek_effective.base_url,
        },
    }


def _selectable_models(current=""):
    from common.deepseek_credentials import selectable_models

    return selectable_models(current=current, fetch_remote=True)
