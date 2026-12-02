import json
import shutil
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import OutsourcingCapture, OutsourcingIngot
from ..outsourcing import demo_photo, seed_demo


@override_settings(DEBUG=True)
class RemovedDebugUploadTests(APITestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp(prefix="debug-upload-tests-")
        self.addCleanup(shutil.rmtree, self.media)
        self.media_override = override_settings(MEDIA_ROOT=self.media)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        seed_demo()
        self.ingot = OutsourcingIngot.objects.get(code="VAR-01-20261017-11")
        self.photo = demo_photo(self.ingot, 1, "watermark")
        self.token = self.client.post("/api/outsourcing/mock-scan/", {
            "ingot_id": str(self.ingot.pk), "process": "forging", "process_pass": 1,
        }, format="json").data["token"]

    def upload(self, **extra):
        return self.client.post("/api/outsourcing/screenshots/", {
            "scan_token": self.token,
            "photo": SimpleUploadedFile("original.png", self.photo, "image/png"), **extra,
        }, format="multipart")

    def test_debug_upload_is_rejected_without_saving_files_or_changing_progress(self):
        for debug in [True, False]:
            with self.subTest(debug=debug), override_settings(DEBUG=debug):
                response = self.upload(debug_upload="true")
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn("调试上传已移除", response.data["detail"])
        self.assertFalse(OutsourcingCapture.objects.exists())
        self.assertFalse(self.ingot.process_reports.filter(process="forging").exists())
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 0)
        self.assertFalse(self.ingot.records.exists())

    def test_normal_upload_preserves_original_and_retry_is_idempotent(self):
        with patch("apps.outsourcing.processing.recognition.DeepSeekClient") as ai:
            response = self.upload()
            ai.assert_not_called()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["recognition_status"], "pending")
        self.assertNotIn("debug_upload", response.data["context"])
        self.assertIsNone(response.data["archived_at"])
        self.assertEqual(response.data["archived_data"], {})
        self.assertEqual(response.data["recognized"], {})
        capture = OutsourcingCapture.objects.get(pk=response.data["id"])
        with capture.photo.open("rb") as source:
            self.assertEqual(source.read(), self.photo)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 0)
        self.assertEqual(self.ingot.current_weight, self.ingot.initial_weight)
        self.assertFalse(self.ingot.records.exists())
        retry = self.upload(session_id=response.data["session_id"])
        self.assertEqual(retry.data["id"], response.data["id"])
        self.assertEqual(OutsourcingCapture.objects.count(), 1)

    def test_normal_recognition_still_rejects_unacceptable_images(self):
        response = self.upload()
        with patch("apps.outsourcing.processing.recognition.DeepSeekClient") as ai:
            ai.return_value.chat.return_value = {"model": "deepseek-flash", "content": json.dumps({
                "quality": {"acceptable": False, "issues": ["图片模糊"]},
                "fields": {"hold_temperature_c": "999"}, "sources": {"hold_temperature_c": "照片1温度"},
            })}
            result = self.client.post(f"/api/outsourcing/screenshots/{response.data['id']}/recognize/", {"scan_token": self.token}, format="json")
            ai.assert_called_once()
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["recognition_status"], "rejected")
        self.assertEqual(result.data["archived_data"], {})
        self.assertIsNone(result.data["archived_at"])

    def test_workspace_no_longer_offers_debug_upload(self):
        for debug in [True, False]:
            with self.subTest(debug=debug), override_settings(DEBUG=debug):
                self.assertNotIn("debug_upload_enabled", self.client.get("/api/outsourcing/workspace/").data)

    def test_normal_upload_still_validates_binding_and_image_contents(self):
        self.assertEqual(self.upload(scan_token="invalid").status_code, 400)
        self.assertEqual(self.upload(photo=SimpleUploadedFile("fake.png", b"invalid")).status_code, 400)
        other = OutsourcingIngot.objects.exclude(pk=self.ingot.pk).first()
        self.assertEqual(self.upload(ingot_id=str(other.pk)).status_code, 400)
        self.assertFalse(OutsourcingCapture.objects.exists())

    def test_removed_endpoint_cannot_change_rejected_or_archived_capture(self):
        response = self.upload()
        capture = OutsourcingCapture.objects.get(pk=response.data["id"])
        for status in ["rejected", "accepted"]:
            with self.subTest(status=status):
                capture.recognition_status = status
                capture.archived_at = timezone.now() if status == "accepted" else None
                capture.archived_data = {"hold_temperature_c": "1160"} if status == "accepted" else {}
                capture.save()
                result = self.client.post(f"/api/outsourcing/screenshots/{capture.pk}/debug-save/", {"scan_token": self.token}, format="json")
                self.assertEqual(result.status_code, 404)
                capture.refresh_from_db()
                self.assertEqual(capture.recognition_status, status)
                self.assertEqual(capture.archived_data, {"hold_temperature_c": "1160"} if status == "accepted" else {})
                self.assertNotIn("debug_upload", capture.context)

    def test_historical_original_is_preserved_and_retry_recognizes_again(self):
        response = self.upload()
        capture = OutsourcingCapture.objects.get(pk=response.data["id"])
        capture.context = {**capture.context, "debug_upload": True}
        capture.recognition_status = "debug_saved"
        capture.recognized = {"quality": {"acceptable": False, "issues": ["图片模糊"]}, "fields": {"hold_temperature_c": "999"}}
        capture.save()
        with capture.photo.open("rb") as source:
            self.assertEqual(source.read(), self.photo)
        with patch("apps.outsourcing.processing.recognition.DeepSeekClient") as ai:
            ai.return_value.chat.return_value = {"model": "deepseek-flash", "content": json.dumps({
                "quality": {"acceptable": True, "issues": []}, "fields": {"hold_temperature_c": "1150"},
                "sources": {"hold_temperature_c": "照片1实际保温温度1150℃"},
            })}
            result = self.client.post(f"/api/outsourcing/screenshots/{capture.pk}/recognize/", {"scan_token": self.token}, format="json")
            ai.return_value.chat.assert_called_once()
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["recognition_status"], "accepted")
        self.assertEqual(result.data["archived_data"]["hold_temperature_c"], "1150")
