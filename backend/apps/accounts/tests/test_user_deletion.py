import secrets
import uuid
from datetime import timedelta

from django.contrib.auth import authenticate, get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.outsourcing.models import OutsourcingIngot, OutsourcingOrder, OutsourcingProgressAdjustment, PdfImportJob
from ..models import UserAccess
from ..users import delete_user


User = get_user_model()


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class UserDeletionTests(TestCase):
    def setUp(self):
        self.password = secrets.token_urlsafe(24)
        self.admin = self.user("admin", "admin")
        self.target = self.user("target", "operator")
        self.client = self.client_for(self.admin)

    def user(self, username, role, **extra):
        user = User.objects.create_user(username=username, password=self.password, **extra)
        UserAccess.objects.create(user=user, role=role, modules=["outsourcing"])
        return user

    def client_for(self, user=None):
        client = APIClient(enforce_csrf_checks=True, HTTP_HOST="localhost")
        if user:
            client.force_login(user)
        client.get("/api/auth/session/")
        return client

    def remove(self, user=None, data=None, client=None):
        client = client or self.client
        return client.delete(
            f"/api/auth/users/{(user or self.target).pk}/",
            {"confirm": True} if data is None else data,
            format="json", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        )

