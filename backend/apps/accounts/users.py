from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import F, Q
from rest_framework.exceptions import ValidationError

from .models import AccountLock, UserAccess
from .permissions import modules_of, password_change_required
from .modules import MODULE_LABELS


User = get_user_model()
ROLE_LABELS = dict(UserAccess.ROLES)


def fail(detail):
    raise ValidationError({"detail": detail})


def assigned_role(user):
    if user.is_superuser:
        return "admin"
    try:
        return user.access.role
    except UserAccess.DoesNotExist:
        return "viewer"


def serialize_user(user):
    role = assigned_role(user)
    return {"id": user.pk, "username": user.username,
        "role": role, "role_label": ROLE_LABELS.get(role, "只读用户"),
        "modules": modules_of(user),
        "module_labels": [MODULE_LABELS[module] for module in modules_of(user)],
        "is_active": user.is_active, "is_superuser": user.is_superuser,
        "must_change_password": password_change_required(user),
        "last_login": user.last_login.isoformat() if user.last_login else None}


def validated_password(value, user):
    if not isinstance(value, str) or len(value) > 128:
        fail("密码须为10至128个字符。")
    try:
        validate_password(value, user)
    except DjangoValidationError as error:
        fail("；".join(error.messages))
    return value


def user_fields(data, user=None):
    if not isinstance(data, dict):
        fail("用户信息格式无效。")
    username = data.get("username", user.username if user else "")
    role = data.get("role", assigned_role(user) if user else "viewer")
    active = data.get("is_active", user.is_active if user else True)
    if not isinstance(username, str) or not 1 <= len(username.strip()) <= 150:
        fail("请填写不超过150个字符的用户名。")
    username = username.strip()
    try:
        User.username_validator(username)
    except DjangoValidationError:
        fail("用户名只能包含字母、数字和 @ . + - _。")
    if not isinstance(role, str) or role not in ROLE_LABELS or type(active) is not bool:
        fail("角色或启用状态无效。")
    duplicates = User.objects.filter(username__iexact=username)
    if user:
        duplicates = duplicates.exclude(pk=user.pk)
    if duplicates.exists():
        fail("该用户名已存在。")
    return username, role, active


def module_fields(data, role, user=None):
    modules = data.get("modules", modules_of(user) if user else [])
    if not isinstance(modules, list) or any(not isinstance(module, str) or module not in MODULE_LABELS for module in modules):
        fail("请选择有效的业务模块。")
    if role == "admin":
        return list(MODULE_LABELS)
    return [module for module in MODULE_LABELS if module in modules]


def lock_accounts():
    # A write lock also works on SQLite, where select_for_update is a no-op.
    AccountLock.objects.get_or_create(pk=1)
    AccountLock.objects.filter(pk=1).update(version=F("version") + 1)


@transaction.atomic
def create_user(data, initial=False):
    lock_accounts()
    if initial and User.objects.exists():
        fail("管理员已初始化，请登录或联系现有管理员。")
    username, role, active = user_fields(data)
    if initial:
        role, active = "admin", True
    modules = module_fields(data, role)
    user = User(username=username, is_active=active)
    user.set_password(validated_password(data.get("password"), user))
    user.save()
    UserAccess.objects.create(user=user, role=role, modules=modules, must_change_password=not initial)
    return user


@transaction.atomic
def update_user(actor, user_id, data):
    lock_accounts()
    user = User.objects.select_related("access").filter(pk=user_id).first()
    if not user:
        fail("用户不存在。")
    username, role, active = user_fields(data, user)
    modules = module_fields(data, role, user)
    current_role = assigned_role(user)
    if actor.pk == user.pk and (not active or role != current_role):
        fail("不能停用自己或修改自己的角色。")
    if user.is_superuser and role != "admin":
        fail("Django超级管理员的角色固定为管理员。")
    administrators = User.objects.filter(is_active=True).filter(Q(is_superuser=True) | Q(access__role="admin"))
    if current_role == "admin" and (not active or role != "admin") and not administrators.exclude(pk=user.pk).exists():
        fail("至少需要保留一名启用的管理员。")
    user.username, user.is_active = username, active
    user.save(update_fields=["username", "is_active"])
    UserAccess.objects.update_or_create(user=user, defaults={"role": role, "modules": modules})
    return User.objects.select_related("access").get(pk=user.pk)


@transaction.atomic
def delete_user(actor, user_id):
    lock_accounts()
    user = User.objects.select_related("access").filter(pk=user_id).first()
    if not user:
        fail("用户不存在。")
    if user.pk == actor.pk:
        fail("不能删除当前登录的账号。")
    administrators = User.objects.filter(is_active=True).filter(Q(is_superuser=True) | Q(access__role="admin"))
    if user.is_active and assigned_role(user) == "admin" and not administrators.exclude(pk=user.pk).exists():
        fail("至少需要保留一名启用的管理员。")
    user.delete()


@transaction.atomic
def reset_password(actor, user_id, password):
    user = User.objects.filter(pk=user_id).first()
    if not user:
        fail("用户不存在。")
    if user.pk == actor.pk:
        fail("请通过个人账号的修改密码功能操作。")
    user.set_password(validated_password(password, user))
    user.save(update_fields=["password"])
    UserAccess.objects.update_or_create(user=user, defaults={"must_change_password": True})
    return user
