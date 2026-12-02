"""材料固定码管理与公开上传分离；公开入口不使用平台登录会话。"""
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from apps.accounts.permissions import Administrator, BusinessPermission, role_of
from apps.accounts.views import client_ip
from ..models import OutsourcingIngot
from . import materials as material_photos
from . import review
from . import pieces
from .authentication import MaterialPhotoAuthentication, MaterialPhotoPermission
from ..validation import fail, ingot_object
from ..views import outsourcing_errors


class MaterialCodePermission(BusinessPermission):
    """只读角色不能取回可供匿名上传的明文能力码。"""
    def has_permission(self, request, view):
        return super().has_permission(request, view) and role_of(request.user) in ["admin", "operator"]


class MaterialPhotoThrottle(SimpleRateThrottle):
    scope = "public_material_photo"
    rate = "60/min"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": client_ip(request)}


def private_response(data, status=200):
    response = Response(data, status=status)
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


@api_view(["GET", "PATCH"])
@permission_classes([MaterialCodePermission])
@outsourcing_errors
def material_code(request, pk):
    ingot = ingot_object(pk)
    if request.method == "PATCH":
        if not isinstance(request.data, dict) or set(request.data) != {"enabled"} or not isinstance(request.data["enabled"], bool):
            fail("请指定是否启用照片提交。")
        OutsourcingIngot.objects.filter(pk=pk).update(photo_upload_enabled=request.data["enabled"])
        ingot.photo_upload_enabled = request.data["enabled"]
    return private_response(material_photos.code_payload(ingot))


@api_view(["GET", "POST"])
@permission_classes([MaterialCodePermission])
@outsourcing_errors
def piece_codes(request, pk):
    ingot = ingot_object(pk)
    if request.method == "POST":
        pieces.create(ingot, request.data)
    return private_response(pieces.payload(ingot))


@api_view(["GET", "POST"])
@authentication_classes([MaterialPhotoAuthentication])
@permission_classes([MaterialPhotoPermission])
@throttle_classes([MaterialPhotoThrottle])
@outsourcing_errors
def public_upload(request):
    token = request.headers.get("X-Upload-Token", "")
    if request.method == "POST":
        return private_response(material_photos.submit(token, request.data, request.FILES),
                                status=200 if request.data.get("validate_only") == "true" else 201)
    return private_response(material_photos.public_summary(request.auth))


@api_view(["POST"])
@permission_classes([Administrator])
@outsourcing_errors
def scan_material(request):
    ingot = material_photos.find_material(request.data.get("token"), require_upload_enabled=False)
    return private_response({"ingot_id": str(ingot.pk), "order_id": str(ingot.order_id)})


@api_view(["GET"])
@permission_classes([Administrator])
@outsourcing_errors
def review_queue(request):
    return private_response(review.queue(request.query_params.get("page", 1)))


@api_view(["GET", "POST"])
@permission_classes([Administrator])
@outsourcing_errors
def review_detail(request, pk):
    if request.method == "GET":
        return private_response(review.detail(pk))
    if request.data.get("action") == "recognize":
        return private_response(review.recognize(pk, request.data))
    if request.data.get("action") == "confirm":
        return private_response(review.confirm(pk, request.data, request.user))
    fail("请选择识别或确认操作。")
