from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.accounts.models import UserAccess
from apps.accounts.testing import AdminAPITestCase
from ..models import OutsourcingIngot, OutsourcingOrder


class AdminMaterialScanTests(AdminAPITestCase):
    def setUp(self):
        factory = "扫码测试工厂"
        self.order = OutsourcingOrder.objects.create(code="SCAN-ORDER", steps=["hot-rolling", "hot-rolling"])
        self.ingot = OutsourcingIngot.objects.create(order=self.order, factory=factory, code="SCAN-MATERIAL",
            initial_weight=100, current_weight=80, completed_steps=2, photo_upload_enabled=False)
        self.url = "/api/outsourcing/material-scan/"

    def test_admin_can_locate_completed_or_paused_material_without_exposing_token(self):
        result = self.client.post(self.url, {"token": self.ingot.photo_code}, format="json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data, {"ingot_id": str(self.ingot.pk), "order_id": str(self.order.pk)})
        self.assertIn("no-store", result["Cache-Control"])
        self.assertNotIn(self.ingot.photo_code, str(result.data))
        self.ingot.refresh_from_db()
        self.assertFalse(self.ingot.photo_upload_enabled)
        self.assertEqual(self.ingot.completed_steps, 2)
        public = APIClient().get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=self.ingot.photo_code)
        self.assertEqual(public.status_code, 403)

    def test_lookup_requires_admin_and_csrf_and_rejects_unknown_code(self):
        client = APIClient(enforce_csrf_checks=True)
        data = {"token": self.ingot.photo_code}
        self.assertEqual(client.post(self.url, data, format="json").status_code, 401)
        user = get_user_model().objects.create_user(username="scan-operator")
        access = UserAccess.objects.create(user=user, role="operator", modules=["outsourcing"])
        client.force_login(user)
        csrf = client.get("/api/auth/session/").cookies["csrftoken"].value
        self.assertEqual(client.post(self.url, data, format="json", HTTP_X_CSRFTOKEN=csrf).status_code, 403)
        access.role = "admin"
        access.save()
        self.assertEqual(client.post(self.url, data, format="json").status_code, 403)
        self.assertEqual(client.post(self.url, data, format="json", HTTP_X_CSRFTOKEN=csrf).status_code, 200)
        for token in [None, "bad-code", "a" * 43]:
            self.assertEqual(self.client.post(self.url, {"token": token}, format="json").status_code, 404)

    def test_workspace_keeps_fixed_route_for_orders_without_materials(self):
        empty = OutsourcingOrder.objects.create(code="EMPTY-ORDER", steps=["hot-rolling", "cold-drawing"])
        result = self.client.get("/api/outsourcing/workspace/")
        self.assertEqual(result.status_code, 200)
        orders = {item["id"]: item for item in result.data["orders"]}
        self.assertEqual(orders[str(empty.pk)]["steps"], empty.steps)
        self.assertEqual(orders[str(self.order.pk)]["steps"], ["hot-rolling", "hot-rolling"])
