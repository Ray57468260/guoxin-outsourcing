"""统一 API 入口检查，防止新增视图漏配认证或误用 AllowAny。"""
from django.http import JsonResponse
from django.utils.cache import patch_cache_control, patch_vary_headers
from rest_framework.exceptions import APIException
from rest_framework.request import Request

from .permissions import BusinessPermission, SessionAuth, role_of


class APIAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path_info.startswith(("/api/", "/media/")):
            patch_cache_control(response, private=True, no_store=True)
            patch_vary_headers(response, ["Cookie", "X-Upload-Token"])
            response["Referrer-Policy"] = "no-referrer"
        return response

    def process_view(self, request, callback, args, kwargs):
        if not request.path_info.startswith("/api/"):
            return None
        from . import views
        from apps.outsourcing.photos.views import public_upload

        # 仅登录引导、登录、首次本机初始化可在无凭证时调用。
        if callback in (views.session, views.sign_in, views.setup, views.captcha):
            return None
        # 该视图独立校验材料凭证，不接受账号会话替代材料授权。
        if callback is public_upload:
            return None
        try:
            authenticated = Request(request, authenticators=[SessionAuth()])
            if not role_of(authenticated.user):
                response = JsonResponse({"detail": "请先登录。", "code": "not_authenticated"}, status=401)
                response["WWW-Authenticate"] = "Session"
                return response
            if callback in (views.sign_out, views.change_password):
                return None
            # 视图自身仍继续执行管理员、对象归属等更细的权限检查。
            permission = BusinessPermission()
            implementation = getattr(callback, "cls", None) or callback
            if not permission.has_permission(authenticated, implementation):
                return JsonResponse({"detail": permission.message}, status=403)
        except APIException as error:
            detail = error.detail if isinstance(error.detail, dict) else {"detail": str(error.detail)}
            return JsonResponse(detail, status=error.status_code)
        return None
