from urllib.parse import urlsplit

from django.contrib.auth import authenticate, get_user_model, login, logout, update_session_auth_hash
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.csrf import csrf_protect
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from . import users as user_accounts
from .models import UserAccess
from .modules import MODULE_LABELS
from .permissions import Administrator
from .login_security import CaptchaThrottle, LoginThrottle, client_ip, consume_challenge, issue_challenge, take_slot
from .models import LoginAttemptWindow


def local_setup(request):
    loopback = ["127.0.0.1", "::1"]
    if request.META.get("REMOTE_ADDR") not in loopback:
        return False
    # The development proxy forwards its client address; a remote browser must
    # not become a local initialization request simply by going through Vite.
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded and any(address.strip() not in loopback for address in forwarded.split(",")):
        return False
    real_ip = request.META.get("HTTP_X_REAL_IP", "").strip()
    if real_ip and real_ip not in loopback:
        return False
    hostname = urlsplit("//" + request.get_host()).hostname
    return hostname in ["localhost", *loopback]


def input_data(request):
    if not isinstance(request.data, dict):
        user_accounts.fail("请求内容必须为对象。")
    return request.data


@api_view(["GET"])
@permission_classes([AllowAny])
def session(request):
    return Response({"user": user_accounts.serialize_user(request.user) if request.user.is_authenticated else None,
        "csrf_token": get_token(request), "setup_required": not get_user_model().objects.exists(),
        "setup_allowed": local_setup(request)})


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
@csrf_protect
def sign_in(request):
    data = input_data(request)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str) or len(username) > 150 or len(password) > 128:
        user_accounts.fail("用户名或密码不正确。")
    consume_challenge(request, data)
    account_key = take_slot("login-account", get_user_model().normalize_username(username.strip()).casefold(), 10, 900)
    user = authenticate(request, username=username.strip(), password=password)
    if not user:
        return Response({"detail": "用户名或密码不正确，或账号已停用。"}, status=400)
    login(request, user)
    LoginAttemptWindow.objects.filter(pk=account_key).delete()
    return Response({"user": user_accounts.serialize_user(user), "csrf_token": get_token(request)})


@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([CaptchaThrottle])
def captcha(request):
    return Response({**issue_challenge(request), "csrf_token": get_token(request)})


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
@csrf_protect
def setup(request):
    if not local_setup(request):
        return Response({"detail": "首次初始化请在服务器本机打开系统完成。"}, status=403)
    user = user_accounts.create_user(request.data, initial=True)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return Response({"user": user_accounts.serialize_user(user), "csrf_token": get_token(request)}, status=201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def sign_out(request):
    logout(request)
    return Response({"detail": "已退出登录。", "csrf_token": get_token(request)})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def change_password(request):
    data = input_data(request)
    old_password = data.get("old_password")
    if not isinstance(old_password, str) or len(old_password) > 128 or not request.user.check_password(old_password):
        user_accounts.fail("当前密码不正确。")
    password = user_accounts.validated_password(request.data.get("password"), request.user)
    if password == old_password:
        user_accounts.fail("新密码不能与当前密码相同。")
    request.user.set_password(password)
    request.user.save(update_fields=["password"])
    UserAccess.objects.filter(user=request.user).update(must_change_password=False)
    update_session_auth_hash(request, request.user)
    request.user.refresh_from_db()
    return Response({"detail": "密码已修改，其他登录会话已失效。", "user": user_accounts.serialize_user(request.user),
        "csrf_token": get_token(request)})


@api_view(["GET", "POST"])
@permission_classes([Administrator])
def users(request):
    if request.method == "POST":
        return Response(user_accounts.serialize_user(user_accounts.create_user(request.data)), status=201)
    items = get_user_model().objects.select_related("access").order_by("username")
    return Response({"results": [user_accounts.serialize_user(user) for user in items], "roles": user_accounts.ROLE_LABELS, "modules": MODULE_LABELS})


@api_view(["PATCH", "DELETE"])
@permission_classes([Administrator])
def user_detail(request, pk):
    if request.method == "DELETE":
        if input_data(request).get("confirm") is not True:
            user_accounts.fail("请确认删除该用户。")
        user_accounts.delete_user(request.user, pk)
        return Response({"detail": "用户已删除，该账号无法继续登录。"})
    return Response(user_accounts.serialize_user(user_accounts.update_user(request.user, pk, request.data)))


@api_view(["POST"])
@permission_classes([Administrator])
def user_password(request, pk):
    user_accounts.reset_password(request.user, pk, input_data(request).get("password"))
    return Response({"detail": "密码已重置，该用户下次登录须修改密码。"})


def csrf_failure(request, reason=""):
    return JsonResponse({"detail": "安全校验失败，请刷新页面后重试。"}, status=403)
