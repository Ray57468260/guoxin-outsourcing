"""既有业务回归测试显式以管理员身份执行；权限测试使用真实登录。"""
from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from .models import UserAccess


class AdminAPITestCase(APITestCase):
    def _pre_setup(self):
        super()._pre_setup()
        self.auth_user = get_user_model().objects.create(
            username="business-test-admin", is_superuser=True, is_active=True)
        self.auth_user.set_unusable_password()
        self.auth_user.save(update_fields=["password"])
        UserAccess.objects.create(user=self.auth_user, role="admin")
        # 查询回归只统计业务查询；认证状态已在进入请求前载入。
        self.auth_user = get_user_model().objects.select_related("access").get(pk=self.auth_user.pk)
        self.client.force_authenticate(self.auth_user)
