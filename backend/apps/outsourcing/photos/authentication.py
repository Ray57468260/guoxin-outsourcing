"""材料固定码只授予本件材料的摘要读取与照片提交权限。"""
import re
from dataclasses import dataclass

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed, NotFound
from rest_framework.permissions import BasePermission

from .materials import find_material
from ..models import OutsourcingIngot


@dataclass(frozen=True)
class MaterialPrincipal:
    material_id: object
    is_authenticated = True
    is_anonymous = False
    # 材料凭证不是平台账号，不能取得 BusinessPermission。
    is_active = False
    is_superuser = False


class MaterialPhotoAuthentication(BaseAuthentication):
    def authenticate_header(self, request):
        return "MaterialToken"

    def authenticate(self, request):
        token = request.headers.get("X-Upload-Token", "")
        error = {"detail": "材料凭证无效或缺失，请重新扫描材料二维码。", "code": "invalid_material_token"}
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            raise AuthenticationFailed(error)
        try:
            ingot = find_material(token)
        except NotFound:
            raise AuthenticationFailed(error) from None
        return MaterialPrincipal(ingot.pk), ingot


class MaterialPhotoPermission(BasePermission):
    message = "请使用对应材料的二维码凭证。"

    def has_permission(self, request, view):
        return (isinstance(request.user, MaterialPrincipal)
            and isinstance(request.auth, OutsourcingIngot)
            and request.user.material_id == request.auth.pk
            and request.auth.photo_upload_enabled)
