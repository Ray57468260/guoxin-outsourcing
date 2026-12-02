from django.conf import settings
from django.db import models
import uuid


class UserAccess(models.Model):
    ROLES = [("admin", "管理员"), ("operator", "业务人员"), ("viewer", "只读用户")]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="access")
    role = models.CharField(max_length=20, choices=ROLES, default="viewer")
    modules = models.JSONField(default=list, blank=True)
    must_change_password = models.BooleanField(default=False)


class AccountLock(models.Model):
    """串行化初始化和管理员变更，防止并发停用最后一个管理员。"""
    version = models.PositiveIntegerField(default=0)


class LoginChallenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner_hash = models.CharField(max_length=64, db_index=True)
    answer_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField(db_index=True)


class LoginAttemptWindow(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    attempts = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)
