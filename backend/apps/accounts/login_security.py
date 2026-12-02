"""网页登录与小程序共用的验证码和跨进程登录限流。"""
import base64
import math
import secrets
import uuid
from datetime import timedelta

import fitz
from django.db import DatabaseError
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from rest_framework.exceptions import APIException, Throttled, ValidationError
from rest_framework.throttling import BaseThrottle

from .models import LoginAttemptWindow, LoginChallenge


CAPTCHA_TTL = 300
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


class LoginSecurityUnavailable(APIException):
    status_code = 503
    default_detail = "登录安全校验暂不可用，请稍后重试。"


def digest(value):
    return salted_hmac("accounts.login-security", value, algorithm="sha256").hexdigest()


def client_ip(request):
    remote = request.META.get("REMOTE_ADDR", "")
    # 仅信任本机 Nginx 覆盖的地址，忽略外部客户端伪造的转发头。
    if remote in ("127.0.0.1", "::1"):
        real = request.META.get("HTTP_X_REAL_IP", "").strip()
        if real:
            return real[:64]
    return remote[:64]


def take_slot(scope, identifier, limit, seconds):
    now = timezone.now()
    key = digest(f"{scope}:{identifier}")
    try:
        LoginAttemptWindow.objects.filter(expires_at__lte=now).delete()
        window, _ = LoginAttemptWindow.objects.get_or_create(
            key=key, defaults={"expires_at": now + timedelta(seconds=seconds)})
        # 单条条件 UPDATE 防止并发请求先读后写导致少计数；多进程共用数据库。
        admitted = LoginAttemptWindow.objects.filter(key=key, attempts__lt=limit).update(attempts=F("attempts") + 1)
    except DatabaseError as error:
        raise LoginSecurityUnavailable() from error
    if not admitted:
        raise Throttled(wait=max(1, math.ceil((window.expires_at - now).total_seconds())),
            detail="尝试次数过多，请稍后重试。")
    return key


class LoginThrottle(BaseThrottle):
    def allow_request(self, request, view):
        take_slot("login-ip", client_ip(request), 10, 60)
        return True


class CaptchaThrottle(BaseThrottle):
    def allow_request(self, request, view):
        take_slot("captcha-ip", client_ip(request), 30, 60)
        return True


def new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(5))


def captcha_png(code):
    # 使用现有 PyMuPDF 栅格化，只返回 PNG，不向客户端暴露文字或可解码答案。
    rng = secrets.SystemRandom()
    with fitz.open() as document:
        page = document.new_page(width=180, height=60)
        page.draw_rect(page.rect, color=None, fill=(0.95, 0.97, 0.99))
        for _ in range(45):
            page.draw_circle(fitz.Point(rng.uniform(2, 178), rng.uniform(2, 58)), rng.uniform(0.4, 1),
                color=None, fill=(0.55, 0.66, 0.78))
        for index, character in enumerate(code):
            point = fitz.Point(12 + index * 33, rng.uniform(39, 47))
            page.insert_text(point, character, fontname=rng.choice(["hebo", "cobo", "tibo"]),
                fontsize=rng.uniform(29, 34), color=(0.08, rng.uniform(0.15, 0.3), 0.4),
                morph=(point, fitz.Matrix(rng.uniform(-12, 12))))
        for _ in range(3):
            page.draw_bezier(fitz.Point(0, rng.uniform(5, 55)), fitz.Point(60, rng.uniform(0, 60)),
                fitz.Point(120, rng.uniform(0, 60)), fitz.Point(180, rng.uniform(5, 55)),
                color=(0.42, 0.52, 0.65), width=0.7)
        return page.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes("png")


def issue_challenge(request):
    owner = request.session.get("login_captcha_owner")
    if not owner:
        owner = secrets.token_urlsafe(32)
        request.session["login_captcha_owner"] = owner
    code = new_code()
    identifier = uuid.uuid4()
    image = captcha_png(code)
    now = timezone.now()
    try:
        LoginChallenge.objects.filter(expires_at__lte=now).delete()
        LoginChallenge.objects.filter(owner_hash=digest(owner)).delete()
        LoginChallenge.objects.create(id=identifier, owner_hash=digest(owner),
            answer_hash=digest(f"{identifier}:{code}"), expires_at=now + timedelta(seconds=CAPTCHA_TTL))
    except DatabaseError as error:
        raise LoginSecurityUnavailable() from error
    return {"captcha_id": str(identifier), "image": "data:image/png;base64," + base64.b64encode(image).decode("ascii"),
        "expires_in": CAPTCHA_TTL}


def consume_challenge(request, data):
    invalid = "验证码错误或已过期，请换一张后重试。"
    try:
        identifier = uuid.UUID(str(data.get("captcha_id", "")))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError({"detail": invalid})
    owner = request.session.get("login_captcha_owner", "")
    try:
        match = LoginChallenge.objects.filter(pk=identifier, owner_hash=digest(owner))
        challenge = match.first() if owner else None
        # 正确、错误答案均销毁本次验证码；并发请求只有一次 DELETE 能成功。
        consumed = match.delete()[0] if challenge else 0
    except DatabaseError as error:
        raise LoginSecurityUnavailable() from error
    answer = data.get("captcha_answer")
    if (not challenge or not consumed or challenge.expires_at <= timezone.now()
            or not isinstance(answer, str) or len(answer) > 16
            or not constant_time_compare(challenge.answer_hash, digest(f"{identifier}:{answer.strip().upper()}"))):
        raise ValidationError({"detail": invalid})
