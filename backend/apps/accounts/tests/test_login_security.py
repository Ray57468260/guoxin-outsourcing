import base64
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import OperationalError, connections
from django.db.models.query import QuerySet
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.exceptions import APIException

from ..login_security import consume_challenge, digest, take_slot
from ..models import LoginAttemptWindow, LoginChallenge, UserAccess
from .captcha_helpers import captcha_payload


class LoginSecurityTests(TestCase):
    def setUp(self):
        self.password = secrets.token_urlsafe(24)
        self.user = get_user_model().objects.create_user(username="captcha-user", password=self.password)
        UserAccess.objects.create(user=self.user, role="admin")
        self.client = self.client_at("198.51.100.1")

    def client_at(self, ip):
        return APIClient(enforce_csrf_checks=True, HTTP_HOST="localhost", REMOTE_ADDR=ip)

    def post(self, fields, client=None, **headers):
        client = client or self.client
        if "csrftoken" not in client.cookies:
            client.get("/api/auth/session/")
        return client.post("/api/auth/login/", {"username": self.user.username, "password": self.password, **fields},
            format="json", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value, **headers)

    def test_captcha_returns_only_png_id_and_expiry_and_is_not_cached(self):
        with patch("apps.accounts.login_security.new_code", return_value="A2B3C"):
            result = self.client.get("/api/auth/captcha/")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(set(result.data), {"captcha_id", "image", "expires_in", "csrf_token"})
        self.assertTrue(base64.b64decode(result.data["image"].split(",", 1)[1]).startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertNotIn("A2B3C", str(result.data))
        self.assertIn("no-store", result["Cache-Control"])
        self.assertEqual(result.data["expires_in"], 300)
        self.assertNotEqual(LoginChallenge.objects.get().answer_hash, "A2B3C")
        self.assertIn("sessionid", self.client.cookies)

    def test_missing_wrong_or_expired_captcha_never_checks_password(self):
        with patch("apps.accounts.views.authenticate") as authenticate:
            self.assertEqual(self.post({}).status_code, 400)
            fields = captcha_payload(self.client)
            self.assertEqual(self.post({**fields, "captcha_answer": "WRONG"}).status_code, 400)
            self.assertEqual(self.post(fields).status_code, 400)
            fields = captcha_payload(self.client)
            LoginChallenge.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
            self.assertEqual(self.post(fields).status_code, 400)
            authenticate.assert_not_called()

    def test_refresh_and_other_browser_cannot_reuse_challenge(self):
        stale = captcha_payload(self.client)
        current = captcha_payload(self.client)
        self.assertEqual(self.post(stale).status_code, 400)
        other = self.client_at("198.51.100.2")
        self.assertEqual(self.post(current, other).status_code, 400)
        self.assertEqual(self.post({**current, "captcha_answer": " a2b3c "}).status_code, 200)
        self.assertEqual(self.post(current).status_code, 400)

    def test_wrong_password_spends_challenge_and_success_resets_account_limit(self):
        fields = captcha_payload(self.client)
        self.assertEqual(self.post({**fields, "password": secrets.token_urlsafe(24)}).status_code, 400)
        self.assertEqual(self.post(fields).status_code, 400)
        fields = captcha_payload(self.client)
        result = self.post(fields)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["user"]["id"], self.user.id)
        self.assertFalse(LoginAttemptWindow.objects.filter(pk=digest("login-account:captcha-user")).exists())
        self.assertEqual(self.client.get("/api/outsourcing/workspace/").status_code, 200)

    def test_account_limit_survives_ip_changes_and_process_cache_clear(self):
        for index in range(10):
            client = self.client_at(f"198.51.100.{index + 1}")
            fields = captcha_payload(client)
            with patch("apps.accounts.views.authenticate", return_value=None):
                self.assertEqual(self.post(fields, client).status_code, 400)
        cache.clear()
        fresh = self.client_at("203.0.113.1")
        with patch("apps.accounts.views.authenticate") as authenticate:
            result = self.post(captcha_payload(fresh), fresh)
            self.assertEqual(result.status_code, 429)
            self.assertTrue(int(result["Retry-After"]) > 0)
            authenticate.assert_not_called()
        LoginAttemptWindow.objects.filter(key=digest("login-account:captcha-user")).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.post(captcha_payload(fresh), fresh).status_code, 200)

    def test_ip_limits_include_missing_captcha_and_ignore_spoofed_headers(self):
        with patch("apps.accounts.views.authenticate") as authenticate:
            for index in range(10):
                self.assertEqual(self.post({}, HTTP_X_REAL_IP=f"203.0.113.{index}", HTTP_X_FORWARDED_FOR=f"203.0.113.{index}").status_code, 400)
            cache.clear()
            self.assertEqual(self.post({}).status_code, 429)
            authenticate.assert_not_called()

    def test_captcha_generation_has_a_separate_rate_limit(self):
        with patch("apps.accounts.login_security.captcha_png", return_value=b"png"):
            for _ in range(30):
                self.assertEqual(self.client.get("/api/auth/captcha/").status_code, 200)
            self.assertEqual(self.client.get("/api/auth/captcha/").status_code, 429)
        self.assertEqual(LoginChallenge.objects.count(), 1)

    def test_csrf_still_required_and_admin_login_cannot_bypass_captcha(self):
        fields = captcha_payload(self.client)
        response = self.client.post("/api/auth/login/", {"username": self.user.username, "password": self.password, **fields}, format="json")
        self.assertEqual(response.status_code, 403)
        for response in [self.client.get("/admin/login/"), self.client.post("/admin/login/", {}, HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value)]:
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response["Location"], "/#/login")

    def test_storage_failure_denies_login_instead_of_disabling_protection(self):
        fields = captcha_payload(self.client)
        with patch("apps.accounts.login_security.LoginAttemptWindow.objects.get_or_create", side_effect=OperationalError("unavailable")), patch("apps.accounts.views.authenticate") as authenticate:
            result = self.post(fields)
            self.assertEqual(result.status_code, 503)
            authenticate.assert_not_called()


class ConcurrentLoginSecurityTests(TransactionTestCase):
    def test_two_requests_cannot_spend_the_same_challenge(self):
        identifier = uuid.uuid4()
        LoginChallenge.objects.create(id=identifier, owner_hash=digest("test-owner"),
            answer_hash=digest(f"{identifier}:A2B3C"), expires_at=timezone.now() + timedelta(minutes=5))
        barrier = Barrier(2)
        original_first = QuerySet.first

        def read_together(queryset):
            result = original_first(queryset)
            if queryset.model is LoginChallenge:
                barrier.wait(timeout=5)
            return result

        def spend(_):
            try:
                consume_challenge(SimpleNamespace(session={"login_captcha_owner": "test-owner"}),
                    {"captcha_id": str(identifier), "captcha_answer": "A2B3C"})
                return 200
            except APIException as error:
                return error.status_code
            finally:
                connections.close_all()

        with patch.object(QuerySet, "first", read_together), ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(spend, range(2)))
        self.assertEqual(statuses.count(200), 1, statuses)
        self.assertFalse(LoginChallenge.objects.exists())

    def test_two_requests_cannot_take_the_last_rate_limit_slot(self):
        key = digest("concurrent:ip")
        LoginAttemptWindow.objects.create(key=key, attempts=9, expires_at=timezone.now() + timedelta(minutes=1))
        barrier = Barrier(2)
        original_get = LoginAttemptWindow.objects.get_or_create

        def read_together(*args, **kwargs):
            result = original_get(*args, **kwargs)
            barrier.wait(timeout=5)
            return result

        def attempt(_):
            try:
                take_slot("concurrent", "ip", 10, 60)
                return 200
            except APIException as error:
                return error.status_code
            finally:
                connections.close_all()

        with patch.object(LoginAttemptWindow.objects, "get_or_create", read_together), ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(attempt, range(2)))
        self.assertEqual(statuses.count(200), 1, statuses)
        self.assertEqual(LoginAttemptWindow.objects.get(pk=key).attempts, 10)
