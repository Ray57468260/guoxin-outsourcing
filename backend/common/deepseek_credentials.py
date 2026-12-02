from dataclasses import dataclass

from common.credential_store import (
    effective_payload,
    update_credentials,
)


OFFICIAL_MODELS = (
    {"id": "deepseek-flash", "label": "deepseek-flash（V4.1-Flash-1017）"},
    {"id": "deepseek-v4-pro", "label": "deepseek-v4-pro（V4-Pro-0813）"},
)
LEGACY_MODEL_MAP = {
    "deepseek-chat": "deepseek-flash",
    "deepseek-reasoner": "deepseek-flash",
    "deepseek-v4-flash": "deepseek-flash",
    "deepseek-v4-flash-vision-exp": "deepseek-flash",
}
ALLOWED_MODELS = tuple(item["id"] for item in OFFICIAL_MODELS)


class DeepSeekSecretError(RuntimeError):
    pass


@dataclass(frozen=True)
class DeepSeekConfig:
    api_key: str
    base_url: str
    model: str

    @property
    def configured(self):
        return bool(self.api_key and self.base_url and self.model)


def normalize_model(model):
    model = str(model or "").strip()
    return LEGACY_MODEL_MAP.get(model, model)


def is_allowed_model(model):
    model = normalize_model(model)
    if model in ALLOWED_MODELS:
        return True
    import re

    return bool(re.fullmatch(r"deepseek-[a-z0-9][a-z0-9._-]{0,64}", model))


def selectable_models(current="", extra_ids=None, fetch_remote=False):
    extra = [str(item).strip() for item in (extra_ids or []) if str(item).strip()]
    if fetch_remote:
        extra.extend(_fetch_remote_model_ids())
    items = [dict(item) for item in OFFICIAL_MODELS]
    seen = {item["id"] for item in items}
    for mid in extra:
        mid = normalize_model(mid)
        if mid not in seen:
            items.append({"id": mid, "label": mid})
            seen.add(mid)
    current = normalize_model(current)
    if current and current not in seen:
        items.append({"id": current, "label": current})
    return items


def _fetch_remote_model_ids():
    config = get_deepseek_config()
    if not config.configured:
        return []
    from common.deepseek_client import DeepSeekClient

    return [str(item).strip() for item in (DeepSeekClient(config).ping().get("models") or []) if str(item).strip()]


def set_deepseek_model(model):
    model = normalize_model(model)
    if not is_allowed_model(model):
        raise ValueError("不支持的 DeepSeek 模型，请选择官网当前模型 deepseek-flash 或 deepseek-v4-pro。")
    update_credentials(deepseek={"model": model})
    return get_deepseek_config()


def get_deepseek_config():
    stored = effective_payload()["deepseek"]
    return DeepSeekConfig(
        api_key=stored["api_key"],
        base_url=stored["base_url"].rstrip("/"),
        model=normalize_model(stored["model"]),
    )


def save_deepseek_config(api_key="", model="", base_url=""):
    api_key = str(api_key or "").strip()
    model = normalize_model(model)
    base_url = str(base_url or "").strip().rstrip("/")
    if not api_key and not get_deepseek_config().api_key:
        raise DeepSeekSecretError("请填写 DeepSeek API Key。")
    update_credentials(deepseek={"api_key": api_key, "model": model, "base_url": base_url})
    return get_deepseek_config()


def delete_deepseek_config():
    update_credentials(
        deepseek={"api_key": "", "model": "", "base_url": ""},
        replace_empty_secrets=True,
    )
