import os
import secrets
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.outsourcing.models import PdfImportJob
from apps.outsourcing.tests import test_pdf_import
from apps.outsourcing.pdf_import import jobs as pdf_jobs
from ..models import UserAccess
from ..users import update_user
from .captcha_helpers import captcha_payload


User = get_user_model()


class AccountTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient(enforce_csrf_checks=True, HTTP_HOST="localhost")
        self.password = secrets.token_urlsafe(24)

    def user(self, username="operator", role="operator", active=True, modules=None):
        user = User.objects.create_user(username=username, password=self.password, is_active=active)
        UserAccess.objects.create(user=user, role=role, modules=["outsourcing"] if modules is None else modules)
        return user

    def post(self, url, data, client=None):
        client = client or self.client
        if "csrftoken" not in client.cookies:
            client.get("/api/auth/session/")
        return client.post(url, data, format="json", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)

    def login(self, user, client=None, password=None):
        client = client or self.client
        response = self.post("/api/auth/login/", {"username": user.username, "password": password or self.password,
            **captcha_payload(client)}, client)
        self.assertEqual(response.status_code, 200, response.data)
        return response


    def test_pdf_tasks_and_temporary_files_are_isolated(self):
        first = self.user("first")
        second = self.user("second")
        test_pdf_import.PdfImportTests.setUp(self)
        with patch.object(pdf_jobs, "dispatch"):
            job = pdf_jobs.create(test_pdf_import.PdfImportTests.upload(self), owner=first)
        self.login(second)
        for suffix in ["", "source/"]:
            self.assertEqual(self.client.get(f"/api/outsourcing/pdf-import/jobs/{job.pk}/{suffix}").status_code, 404)
        self.assertEqual(self.post(f"/api/outsourcing/pdf-import/jobs/{job.pk}/confirm/", {"draft": {}}).status_code, 404)
        self.assertEqual(self.client.get(f"/media/{job.source_file.name}").status_code, 403)
        self.assertEqual(self.client.get(f"/media/other/../{job.source_file.name}").status_code, 403)
        self.assertEqual(self.client.get(f"/media/{job.source_file.name.upper()}").status_code, 403)
        alias = job.source_file.name.replace("pdf_import_jobs/", "pdf_import_jobs./")
        self.assertEqual(self.client.get(f"/media/{alias}").status_code, 403)
        self.login(first)
        self.assertEqual(self.client.get(f"/api/outsourcing/pdf-import/jobs/{job.pk}/").status_code, 200)

    def test_authenticated_download_remains_available(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            Path(directory, "attachments").mkdir()
            Path(directory, "attachments", "original.txt").write_text("test attachment", encoding="utf-8")
            self.assertEqual(self.client.get("/media/attachments/original.txt").status_code, 401)
            self.login(self.user(role="viewer"))
            response = self.client.get("/media/attachments/original.txt")
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response["Location"], "https://cos.test/attachments/original.txt")

    def test_login_is_throttled_and_invalid_payload_is_handled(self):
        self.client.get("/api/auth/session/")
        self.assertEqual(self.post("/api/auth/login/", []).status_code, 400)
        for _ in range(9):
            self.post("/api/auth/login/", {"username": "missing", "password": "invalid"})
        self.assertEqual(self.post("/api/auth/login/", {}).status_code, 429)

    def test_login_limit_cannot_be_bypassed_with_session_or_forwarded_header(self):
        self.login(self.user())
        for index in range(9):
            self.client.post("/api/auth/login/", {"username": "missing", "password": "invalid"}, format="json",
                HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value, HTTP_X_FORWARDED_FOR=f"10.0.0.{index}")
        self.assertEqual(self.post("/api/auth/login/", {}).status_code, 429)

    def test_login_limit_uses_nginx_real_ip_only_from_loopback(self):
        user = self.user(username="remote-user")
        self.client.get("/api/auth/session/")
        for index in range(10):
            self.client.post(
                "/api/auth/login/",
                {"username": "missing", "password": "invalid"},
                format="json",
                REMOTE_ADDR="127.0.0.1",
                HTTP_X_REAL_IP="203.0.113.20",
                HTTP_X_FORWARDED_FOR=f"10.0.0.{index}",
                HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value,
            )
        blocked = self.client.post(
            "/api/auth/login/",
            {"username": user.username, "password": self.password},
            format="json",
            REMOTE_ADDR="127.0.0.1",
            HTTP_X_REAL_IP="203.0.113.20",
            HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value,
        )
        self.assertEqual(blocked.status_code, 429)
        other = APIClient(enforce_csrf_checks=True, HTTP_HOST="localhost", REMOTE_ADDR="127.0.0.1")
        other.get("/api/auth/session/")
        allowed = other.post(
            "/api/auth/login/",
            {"username": user.username, "password": self.password, **captcha_payload(other, HTTP_X_REAL_IP="203.0.113.21")},
            format="json",
            HTTP_X_REAL_IP="203.0.113.21",
            HTTP_X_CSRFTOKEN=other.cookies["csrftoken"].value,
        )
        self.assertEqual(allowed.status_code, 200, allowed.data)
        direct = APIClient(enforce_csrf_checks=True, HTTP_HOST="localhost", REMOTE_ADDR="198.51.100.8")
        direct.get("/api/auth/session/")
        ignored = direct.post(
            "/api/auth/login/",
            {"username": "missing", "password": "invalid"},
            format="json",
            HTTP_X_REAL_IP="203.0.113.99",
            HTTP_X_CSRFTOKEN=direct.cookies["csrftoken"].value,
        )
        self.assertNotEqual(ignored.status_code, 429)


class EnsureAdminCommandTests(TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"OUTSOURCING_ADMIN_USERNAME": "", "OUTSOURCING_ADMIN_PASSWORD": ""}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_creates_admin_before_listen_and_skips_when_present(self):
        with patch.dict(os.environ, {"OUTSOURCING_ADMIN_USERNAME": "root-admin", "OUTSOURCING_ADMIN_PASSWORD": "Guoxin-plat-admin-19"}, clear=False):
            call_command("ensure_admin")
        user = User.objects.get()
        self.assertEqual(user.username, "root-admin")
        self.assertTrue(user.check_password("Guoxin-plat-admin-19"))
        self.assertEqual(user.access.role, "admin")
        self.assertEqual(user.access.modules, ["outsourcing"])
        self.assertFalse(user.access.must_change_password)
        session = APIClient(HTTP_HOST="localhost").get("/api/auth/session/")
        self.assertFalse(session.data["setup_required"])
        with patch.dict(os.environ, {"OUTSOURCING_ADMIN_USERNAME": "other", "OUTSOURCING_ADMIN_PASSWORD": "another-long-secret"}, clear=False):
            call_command("ensure_admin")
        self.assertEqual(User.objects.count(), 1)
        self.assertTrue(User.objects.get().check_password("Guoxin-plat-admin-19"))

    def test_requires_environment_variables(self):
        with self.assertRaisesMessage(CommandError, "linux_env.sh"):
            call_command("ensure_admin")
        with patch.dict(os.environ, {"OUTSOURCING_ADMIN_USERNAME": "root-admin", "OUTSOURCING_ADMIN_PASSWORD": "1234567890"}, clear=False):
            with self.assertRaises(CommandError):
                call_command("ensure_admin")
        self.assertFalse(User.objects.exists())
