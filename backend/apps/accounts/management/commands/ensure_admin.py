import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import ValidationError

from apps.accounts import users as user_accounts


class Command(BaseCommand):
    help = "在网站开始监听之前创建首个管理员。已有用户时不改动。"

    def handle(self, *args, **options):
        if get_user_model().objects.exists():
            self.stdout.write("已有账号，跳过管理员初始化。")
            return
        username, password = self._credentials()
        try:
            user = user_accounts.create_user({"username": username, "password": password}, initial=True)
        except ValidationError as exc:
            raise CommandError(_validation_detail(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"已创建管理员 {user.username}。初始化入口已关闭。"))

    def _credentials(self):
        username = os.environ.get("OUTSOURCING_ADMIN_USERNAME", "").strip()
        password = os.environ.get("OUTSOURCING_ADMIN_PASSWORD", "")
        if not username or not password:
            raise CommandError(
                "请在 linux_env.sh 中设置 OUTSOURCING_ADMIN_USERNAME 和 OUTSOURCING_ADMIN_PASSWORD，并在启动前执行 source linux_env.sh。"
            )
        return username, password


def _validation_detail(exc):
    detail = exc.detail
    if isinstance(detail, dict) and "detail" in detail:
        message = detail["detail"]
        if isinstance(message, list):
            message = message[0]
        return str(message)
    return str(detail)
