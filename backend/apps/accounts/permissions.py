from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission, SAFE_METHODS

from .models import UserAccess
from .modules import MODULE_LABELS


def role_of(user):
    if not user or not user.is_authenticated or not user.is_active:
        return ""
    if user.is_superuser:
        return "admin"
    try:
        return user.access.role
    except UserAccess.DoesNotExist:
        return "viewer"


def password_change_required(user):
    try:
        return user.access.must_change_password
    except UserAccess.DoesNotExist:
        return False


def modules_of(user):
    if user.is_superuser:
        return list(MODULE_LABELS)
    try:
        access = user.access
    except UserAccess.DoesNotExist:
        return []
    if access.role == "admin":
        return list(MODULE_LABELS)
    return [module for module in MODULE_LABELS if module in access.modules]


def has_module(user, module):
    return bool(role_of(user)) and module in modules_of(user)


def view_module(view):
    implementation = getattr(view, "__module__", view.__class__.__module__)
    if implementation.startswith("apps.outsourcing."):
        return "outsourcing"
    return None


class SessionAuth(SessionAuthentication):
    def authenticate_header(self, request):
        return "Session"

    def enforce_csrf(self, request):
        try:
            # 中间件和视图都可能认证；CSRF 检查不能提前消耗 JSON 请求体。
            super().enforce_csrf(getattr(request, "_request", request))
        except PermissionDenied:
            raise PermissionDenied("安全校验失败，请刷新页面后重试。")


class BusinessPermission(BasePermission):
    message = "当前账号无权执行此操作。"

    def has_permission(self, request, view):
        role = role_of(request.user)
        if not role:
            return False
        if password_change_required(request.user):
            self.message = "请先修改初始密码。"
            return False
        if role != "admin" and not has_module(request.user, view_module(view)):
            self.message = "当前账号未获授权访问此模块。"
            return False
        return request.method in SAFE_METHODS or role in ["admin", "operator"]


class Administrator(BusinessPermission):
    message = "此功能仅管理员可用。"

    def has_permission(self, request, view):
        return super().has_permission(request, view) and role_of(request.user) == "admin"


class AdministratorWrite(BusinessPermission):
    message = "编辑加工明细与照片仅管理员可用。"

    def has_permission(self, request, view):
        return super().has_permission(request, view) and (
            request.method in SAFE_METHODS or role_of(request.user) == "admin")


def api_exception_handler(error, context):
    from common.cos_storage import CosStorageError
    if isinstance(error, CosStorageError):
        from rest_framework.response import Response
        return Response({"detail": str(error)}, status=502)
    from rest_framework.views import exception_handler

    response = exception_handler(error, context)
    if response is not None and response.status_code == 401 and not (
        isinstance(response.data, dict) and response.data.get("code") == "invalid_material_token"
    ):
        response.data = {"detail": "请先登录。", "code": "not_authenticated"}
    return response
