"""独立部署密钥；不再使用源码常量签署会话和材料工序票据。"""
import os
import secrets
import tempfile
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def deployment_secret(directory):
    configured = os.environ.get("DJANGO_SECRET_KEY")
    if configured is not None:
        key = configured.strip()
    else:
        path = Path(directory) / ".django-secret-key"
        if not path.exists():
            # 先写完整临时文件，再以硬链接原子创建；多个进程启动时不覆盖彼此的密钥。
            staged = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=directory,
                        prefix=".django-secret-", delete=False) as output:
                    staged = Path(output.name)
                    output.write(secrets.token_urlsafe(64))
                    output.flush()
                    os.fsync(output.fileno())
                try:
                    os.link(staged, path)
                except FileExistsError:
                    pass
            finally:
                if staged:
                    staged.unlink(missing_ok=True)
        key = path.read_text(encoding="ascii").strip()
        if os.name != "nt":
            path.chmod(0o600)
    if len(key) < 50:
        raise ImproperlyConfigured("Django 签名密钥至少需要50个字符，请配置独立随机密钥。")
    return key
