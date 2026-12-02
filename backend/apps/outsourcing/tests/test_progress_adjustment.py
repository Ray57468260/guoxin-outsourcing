import uuid

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import UserAccess
from apps.accounts.testing import AdminAPITestCase
from ..models import MaterialPhotoSubmission, OutsourcingProgressAdjustment
from .test_detail_edit import DetailEditTests


@override_settings(STORAGES={"default": {"BACKEND": "common.testing.TestMemoryStorage"}})
class ProgressAdjustmentTests(AdminAPITestCase):
    setUp = DetailEditTests.setUp

    def url(self):
        return f"/api/outsourcing/ingots/{self.ingot.pk}/progress/"

    def payload(self, target, **extra):
        self.ingot.refresh_from_db()
        return {"request_id": str(uuid.uuid4()), "confirm": True, "version": self.ingot.version,
            "completed_steps": target, "reason": "本地回归调试", **extra}

    def post(self, data):
        return self.client.post(self.url(), data, format="json")

    def test_rewind_preserves_evidence_and_audit_and_reopens_qr(self):
        capture = self.captures[0]
        capture.context.update(review_confirmed_at="2026-10-01", review_revision="old-review")
        capture.save()
        MaterialPhotoSubmission.objects.create(ingot=self.ingot, capture=capture, process=capture.process,
            process_pass=1, submission_id=uuid.uuid4(), sha256="a" * 64)
        token = self.ingot.photo_code
        result = self.post(self.payload(0))
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["completed_steps"], 0)
        self.assertEqual(result.data["current_weight"], "100.000")
        self.assertFalse(self.ingot.records.exists())
        self.assertEqual(self.ingot.captures.count(), 2)
        capture.refresh_from_db()
        self.assertTrue(capture.photo.storage.exists(capture.photo.name))
        self.assertNotIn("review_revision", capture.context)
        self.assertNotIn("review_confirmed_at", capture.context)
        audit = OutsourcingProgressAdjustment.objects.get(ingot=self.ingot)
        self.assertEqual(len(audit.before["records"]), 2)
        self.assertEqual((audit.before_steps, audit.after_steps), (2, 0))
        self.assertIsNotNone(audit.actor_id)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.photo_code, token)
        self.assertEqual(self.ingot.order.steps, ["hot-rolling", "cold-drawing", "peeling", "finishing"])
        summary = APIClient().get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=token).data
        self.assertFalse(summary["completed"])
        self.assertEqual(summary["choices"][0]["process"], "hot-rolling")
        workspace = self.client.get("/api/outsourcing/workspace/").data
        material = next(item for item in workspace["ingots"] if item["id"] == str(self.ingot.pk))
        self.assertEqual(material["completed_steps"], 0)
        self.assertEqual(material["process_route"][0]["status"], "待审核")

    def test_forward_is_sequential_atomic_and_requests_are_idempotent(self):
        rollback = self.payload(0)
        self.assertEqual(self.post(rollback).status_code, 200)
        self.assertEqual(self.post(rollback).status_code, 200)
        self.assertEqual(OutsourcingProgressAdjustment.objects.count(), 1)
        rows = [{"sequence": 1, "performed_at": "2026-10-01", "output_weight": "90"},
                {"sequence": 2, "performed_at": "2026-10-02", "output_weight": "95"}]
        before_version = self.ingot.__class__.objects.get(pk=self.ingot.pk).version
        failed = self.post(self.payload(2, steps=rows))
        self.assertEqual(failed.status_code, 400, failed.data)
        self.ingot.refresh_from_db()
        self.assertEqual((self.ingot.completed_steps, self.ingot.version), (0, before_version))
        self.assertFalse(self.ingot.records.exists())
        self.assertEqual(OutsourcingProgressAdjustment.objects.count(), 1)
        rows[1]["output_weight"] = "80"
        forward = self.payload(2, steps=rows)
        result = self.post(forward)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["completed_steps"], 2)
        self.assertEqual(result.data["current_weight"], "80.000")
        self.assertEqual(self.ingot.records.count(), 2)
        self.assertEqual(self.post(forward).status_code, 200)
        self.assertEqual(OutsourcingProgressAdjustment.objects.count(), 2)
        self.assertEqual(self.post({**forward, "completed_steps": 1}).status_code, 400)

    def test_bad_target_stale_version_missing_actuals_and_wrong_weight_rejected(self):
        for data in [self.payload(-1), self.payload(5), self.payload(True), self.payload(0, version=0),
                     self.payload(0, confirm=False), self.payload(0, reason=""),
                     self.payload(0, current_weight="1"), self.payload(3),
                     self.payload(3, steps=[{"sequence": 4, "output_weight": "70", "performed_at": "2026-10-03"}])]:
            with self.subTest(data=data):
                self.assertEqual(self.post(data).status_code, 400)
                self.ingot.refresh_from_db()
                self.assertEqual(self.ingot.completed_steps, 2)
                self.assertEqual(self.ingot.records.count(), 2)
        self.assertFalse(OutsourcingProgressAdjustment.objects.exists())

    def test_only_admin_with_csrf_can_adjust(self):
        client = APIClient(enforce_csrf_checks=True)
        data = self.payload(0)
        self.assertEqual(client.post(self.url(), data, format="json").status_code, 401)
        user = get_user_model().objects.create_user(username="progress-operator")
        access = UserAccess.objects.create(user=user, role="operator", modules=["outsourcing"])
        client.force_login(user)
        csrf = client.get("/api/auth/session/").cookies["csrftoken"].value
        self.assertEqual(client.post(self.url(), data, format="json", HTTP_X_CSRFTOKEN=csrf).status_code, 403)
        access.role = "admin"
        access.save()
        self.assertEqual(client.post(self.url(), data, format="json").status_code, 403)
        self.assertEqual(client.post(self.url(), data, format="json", HTTP_X_CSRFTOKEN=csrf).status_code, 200)
