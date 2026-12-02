import json
import shutil
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import ProcessTrackingRecord, OutsourcingCapture, OutsourcingIngot
from ..outsourcing import demo_photo, seed_demo
from ..processing.prompts import prompt_snapshot


class HotRollingTrackingTests(APITestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = tempfile.mkdtemp(prefix="hot-rolling-")
        cls.override = override_settings(MEDIA_ROOT=cls.media)
        cls.override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.override.disable()
        shutil.rmtree(cls.media)

    @classmethod
    def setUpTestData(cls):
        seed_demo()

    def setUp(self):
        self.ingot = OutsourcingIngot.objects.get(code="VAR-01-20261017-11")
        self.photo = demo_photo(self.ingot, 1, "watermark")
        self.url = f"/api/outsourcing/ingots/{self.ingot.pk}/hot-rolling-report/"

    def upload(self, number=1, process="hot-rolling", photo_count=1):
        scan = self.client.post("/api/outsourcing/mock-scan/", {"ingot_id": str(self.ingot.pk), "process": process, "process_pass": number}, format="json")
        self.assertEqual(scan.status_code, 200, scan.data)
        token = scan.data["token"]
        result = self.client.post("/api/outsourcing/screenshots/", {"scan_token": token, "photos": [SimpleUploadedFile(f"photo{i}.png", self.photo, "image/png") for i in range(photo_count)]}, format="multipart")
        self.assertEqual(result.status_code, 201, result.data)
        return result.data, token

    def recognize(self, uploaded, fields, sources=None, **extra):
        capture, token = uploaded
        evidence = {key: f"照片1实际记录 {value}" for key, value in fields.items()}
        evidence.update(sources or {})
        with patch("apps.outsourcing.processing.recognition.DeepSeekClient") as factory:
            factory.return_value.chat.return_value = {"model": "deepseek-flash", "content": json.dumps({"fields": fields, "sources": evidence, "quality": {"acceptable": True, "issues": []}, **extra})}
            result = self.client.post(f"/api/outsourcing/screenshots/{capture['id']}/recognize/", {"scan_token": token}, format="json")
            self.assertEqual(result.status_code, 200, result.data)
            self.messages = factory.return_value.chat.call_args.args[0]
            return result.data

    def test_multi_image_session_then_supplement_completes_same_record(self):
        before = (self.ingot.completed_steps, self.ingot.current_weight)
        uploaded = self.upload(photo_count=2)
        record = ProcessTrackingRecord.objects.get(process="hot-rolling", ingot=self.ingot, process_pass=1)
        self.assertEqual(record.data["status"], "incomplete")
        self.recognize(uploaded, {"hold_temperature_c": 1160, "hold_minutes": 180, "product_spec_mm": "φ70", "initial_temperature_c": 1100, "final_temperature_c": 900})
        self.assertEqual(len([item for item in self.messages[1]["content"] if item["type"] == "image_url"]), 2)
        second = self.upload()
        self.assertNotEqual(second[0]["session_id"], uploaded[0]["session_id"])
        self.recognize(second, {"weight_reading": 479, "weight_unit": "kg"})
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(report["record_id"], str(record.pk))
        self.assertEqual(report["status"], "recorded")
        self.assertEqual(report["title"], "工艺记录表")
        self.assertEqual(report["form_code"], "GXCGC-RZ-JL001  A/1")
        self.assertEqual(report["values"]["product_spec_mm"], "Φ70")
        self.assertEqual(report["photo_count"], 3)
        self.assertEqual(report["session_count"], 2)
        self.ingot.refresh_from_db()
        self.assertEqual((self.ingot.completed_steps, self.ingot.current_weight), before)
        html = self.client.get(self.url, {"process_pass": 1, "download": "html"}).content.decode()
        for label in ["热轧单位", "热轧设备", "初轧温度", "终轧温度", "轧后成品规格", "产出重量（kg）"]:
            self.assertIn(label, html)
        self.assertNotIn("锻造工艺跟踪记录表", html)
        self.assertNotIn("锻后成品规格", html)

    def test_forging_and_hot_rolling_passes_do_not_mix(self):
        # 重复加工必须在生产订单和委外路线中显式列出。
        self.ingot.order.steps = ["forging", "hot-rolling", "hot-rolling", "annealing"]
        self.ingot.order.save(update_fields=["steps"])
        for operation, process in zip(self.ingot.order.production_order.operations.all(), self.ingot.order.steps):
            operation.process = process
            operation.save(update_fields=["process"])
        self.recognize(self.upload(process="forging"), {"hold_temperature_c": 1000})
        self.recognize(self.upload(), {"hold_temperature_c": 1160})
        self.recognize(self.upload(number=2), {"hold_temperature_c": 1150})
        self.assertEqual(self.client.get(self.url, {"process_pass": 1}).data["values"]["hold_temperature_c"], "1160")
        self.assertEqual(self.client.get(self.url, {"process_pass": 2}).data["values"]["hold_temperature_c"], "1150")
        self.assertEqual(self.client.get(self.url.replace("hot-rolling-report", "forging-report"), {"process_pass": 1}).data["values"]["hold_temperature_c"], "1000")

    def test_fixed_hot_rolling_prompt_saved_at_upload(self):
        uploaded = self.upload()
        capture = OutsourcingCapture.objects.get(pk=uploaded[0]["id"])
        snapshot = capture.context["recognition_prompt"]
        self.assertEqual(snapshot["id"], "processing-hot-rolling")
        with patch("apps.outsourcing.processing.recognition.prompt_snapshot", side_effect=AssertionError("must use snapshot")):
            response = self.recognize(uploaded, {"hold_temperature_c": 1160})
        self.assertEqual(response["recognized"]["prompt_sha256"], snapshot["sha256"])
        self.assertEqual(self.messages[0]["content"], snapshot["system"])
        self.assertIn("初轧", snapshot["system"])
        self.assertNotIn("锻造", snapshot["system"])

    def test_legacy_thermal_snapshot_does_not_turn_cursor_into_holding_temperature(self):
        uploaded = self.upload()
        capture = OutsourcingCapture.objects.get(pk=uploaded[0]["id"])
        capture.context["recognition_prompt"] = prompt_snapshot("thermal")
        capture.save(update_fields=["context"])
        result = self.recognize(uploaded, {"temperature": "975.53", "temperature_source": "光标Y轴值", "query_start": "2026-10-17 08:00:00"})
        self.assertEqual(result["recognized"]["prompt_version"], "v2")
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(report["values"]["hold_temperature_c"], "")
        self.assertEqual(report["values"]["hold_minutes"], "")

    def test_bad_photo_rejected_and_unknown_weight_not_recorded(self):
        result = self.recognize(self.upload(), {"hold_temperature_c": 975, "weight_reading": 479}, {"hold_temperature_c": "照片1光标Y轴值"})
        self.assertEqual(result["recognition_status"], "rejected")
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertTrue(report["saved"])
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["values"]["weight_kg"], "")
        self.assertIn("轧后成品规格（mm）", report["missing_fields"])

    def test_single_field_photo_is_accepted_without_other_fields(self):
        for fields, key in [({"hold_temperature_c": 1160}, "hold_temperature_c"),
                            ({"weight_reading": 479, "weight_unit": "kg"}, "weight_kg")]:
            with self.subTest(fields=fields):
                result = self.recognize(self.upload(), fields)
                self.assertEqual(result["recognition_status"], "accepted")
                self.assertTrue(result["archived_data"][key])
                self.assertEqual(result["archived_data"]["product_spec_mm"], "")
