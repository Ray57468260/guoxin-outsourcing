import json
import shutil
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import ProcessTrackingRecord, OutsourcingCapture, OutsourcingIngot
from ..outsourcing import demo_photo, seed_demo


class ForgingTrackingTests(APITestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = tempfile.mkdtemp(prefix="forging-tracking-")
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
        self.url = f"/api/outsourcing/ingots/{self.ingot.pk}/forging-report/"

    def upload(self, number=1, ingot=None):
        scan = self.client.post("/api/outsourcing/mock-scan/", {"ingot_id": str((ingot or self.ingot).pk), "process": "forging", "process_pass": number}, format="json")
        self.assertEqual(scan.status_code, 200, scan.data)
        token = scan.data["token"]
        result = self.client.post("/api/outsourcing/screenshots/", {"scan_token": token, "photos": [SimpleUploadedFile("test.png", self.photo, "image/png")]}, format="multipart")
        self.assertEqual(result.status_code, 201, result.data)
        return result.data, token

    def recognize(self, upload, fields, sources=None, **extra):
        capture, token = upload
        evidence = {key: f"照片1实际记录栏 {value}" for key, value in fields.items()}
        evidence.update(sources or {})
        with patch("apps.outsourcing.processing.recognition.DeepSeekClient") as factory:
            factory.return_value.chat.return_value = {"model": "deepseek-flash", "content": json.dumps({"quality": {"acceptable": True, "issues": []}, "fields": fields, "sources": evidence, **extra})}
            response = self.client.post(f"/api/outsourcing/screenshots/{capture['id']}/recognize/", {"scan_token": token}, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            self.messages = factory.return_value.chat.call_args.args[0] if factory.return_value.chat.called else None
            return response.data

    def test_upload_creates_record_then_partial_photos_complete_same_record(self):
        original_weight, progress = self.ingot.current_weight, self.ingot.completed_steps
        first = self.upload()
        record = ProcessTrackingRecord.objects.get(process="forging", ingot=self.ingot, process_pass=1)
        self.assertEqual(record.data["status"], "incomplete")
        response = self.recognize(first, {"hold_temperature_c": 1160, "hold_start": "2026-10-17 08:00:00", "hold_end": "2026-10-17 10:00:00"})
        self.assertEqual(response["recognition_status"], "accepted")
        second = self.upload()
        self.assertNotEqual(first[0]["session_id"], second[0]["session_id"])
        self.recognize(second, {"product_spec_mm": "150x150x1000", "weight_reading": "0.479", "weight_unit": "t", "weight_basis": "net"})
        result = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(result["record_id"], str(record.pk))
        self.assertTrue(result["saved"])
        self.assertEqual(result["status"], "recorded")
        self.assertEqual(result["values"]["hold_minutes"], "120")
        self.assertEqual(result["values"]["product_spec_mm"], "150×150×1000")
        self.assertEqual(result["values"]["weight_kg"], "479")
        self.assertEqual(result["values"]["weight_basis"], "net")
        self.assertEqual(result["session_count"], 2)
        self.ingot.refresh_from_db()
        self.assertEqual((self.ingot.current_weight, self.ingot.completed_steps), (original_weight, progress))

    def test_cursor_temperature_and_query_duration_never_become_holding_data(self):
        result = self.recognize(self.upload(), {"hold_temperature_c": "975.53", "hold_minutes": 120}, {"hold_temperature_c": "照片1光标Y轴值975.53", "hold_minutes": "照片1查询时长2小时"})
        self.assertEqual(result["recognition_status"], "rejected")
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(report["values"]["hold_temperature_c"], "")
        self.assertEqual(report["values"]["hold_minutes"], "")
        self.assertEqual(report["photo_count"], 1)

    def test_uncertain_weight_or_missing_unit_is_not_assumed_kg(self):
        for fields, uncertain in [({"weight_reading": 479}, []), ({"weight_reading": 479, "weight_unit": "kg"}, ["weight_reading"])]:
            with self.subTest(fields=fields):
                result = self.recognize(self.upload(), fields, uncertain_fields=uncertain)
                self.assertEqual(result["recognition_status"], "rejected")
        self.assertEqual(self.client.get(self.url, {"process_pass": 1}).data["values"]["weight_kg"], "")

    def test_pass_and_material_reports_are_isolated(self):
        # 重复加工必须在生产订单和委外路线中显式列出。
        self.ingot.order.steps = ["forging", "forging", "annealing", "finishing"]
        self.ingot.order.save(update_fields=["steps"])
        for operation, process in zip(self.ingot.order.production_order.operations.all(), self.ingot.order.steps):
            operation.process = process
            operation.save(update_fields=["process"])
        other = OutsourcingIngot.objects.exclude(order=self.ingot.order).first()
        for number, ingot, weight in [(1, self.ingot, 100), (2, self.ingot, 90), (1, other, 200)]:
            self.recognize(self.upload(number, ingot), {"weight_reading": weight, "weight_unit": "kg"})
        self.assertEqual(self.client.get(self.url, {"process_pass": 1}).data["values"]["weight_kg"], "100")
        self.assertEqual(self.client.get(self.url, {"process_pass": 2}).data["values"]["weight_kg"], "90")
        self.assertEqual(ProcessTrackingRecord.objects.get(process="forging", ingot=other).data["values"]["weight_kg"], "200")

    def test_duplicates_not_added_and_conflicting_values_are_blank(self):
        for weight in [100, 100]:
            self.recognize(self.upload(), {"weight_reading": weight, "weight_unit": "kg", "product_spec_mm": "150.0×150"})
        self.assertEqual(self.client.get(self.url, {"process_pass": 1}).data["values"]["weight_kg"], "100")
        self.recognize(self.upload(), {"weight_reading": 90, "weight_unit": "kg", "product_spec_mm": "150×150"})
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(report["values"]["weight_kg"], "")
        self.assertEqual(report["values"]["product_spec_mm"], "150×150")
        self.assertNotIn("warnings", report)

    def test_inconsistent_holding_duration_rejected_without_filling_report(self):
        result = self.recognize(self.upload(), {"hold_temperature_c": 1160, "hold_minutes": 60, "hold_start": "2026-10-17 08:00:00", "hold_end": "2026-10-17 10:00:00"})
        self.assertEqual(result["recognition_status"], "rejected")
        self.assertEqual(self.client.get(self.url, {"process_pass": 1}).data["status"], "incomplete")

    def test_fixed_prompt_is_pinned_and_html_escapes_photo_text(self):
        uploaded = self.upload()
        capture = OutsourcingCapture.objects.get(pk=uploaded[0]["id"])
        snapshot = capture.context["recognition_prompt"]
        with patch("apps.outsourcing.processing.recognition.prompt_snapshot", side_effect=AssertionError("must use saved prompt")):
            result = self.recognize(uploaded, {"weight_reading": 479, "weight_unit": "kg", "surface_quality": "<script>alert(1)</script>"})
        self.assertEqual(result["recognized"]["prompt_id"], "processing-forging")
        self.assertEqual(result["recognized"]["prompt_sha256"], snapshot["sha256"])
        self.assertEqual(self.messages[0]["content"], snapshot["system"])
        self.assertEqual(len(self.messages), 2)
        html = self.client.get(self.url, {"process_pass": 1, "download": "html"})
        self.assertEqual(html.status_code, 200)
        text = html.content.decode()
        self.assertIn("工艺记录表", text)
        self.assertIn("479", text)
        self.assertIn("&lt;script&gt;", text)
        self.assertNotIn("<script>alert", text)
        self.assertIn("attachment", html["Content-Disposition"])

    def test_rejected_quality_keeps_photo_but_not_model_values(self):
        result = self.recognize(self.upload(), {"hold_temperature_c": 1160}, quality={"acceptable": False, "issues": ["截图模糊"], "retake_hint": "补拍清晰保温记录"})
        self.assertEqual(result["recognition_status"], "rejected")
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertTrue(report["saved"])
        self.assertEqual(report["values"]["hold_temperature_c"], "")
        self.assertEqual(report["photos"][0]["status"], "rejected")

    def test_non_string_source_is_not_valid_evidence(self):
        result = self.recognize(self.upload(), {"weight_reading": 479, "weight_unit": "kg"}, {"weight_unit": None})
        self.assertEqual(result["recognition_status"], "rejected")
        self.assertEqual(self.client.get(self.url, {"process_pass": 1}).data["values"]["weight_kg"], "")

    def test_specification_requirement_mismatch_rejected(self):
        uploaded = self.upload()
        capture = OutsourcingCapture.objects.get(pk=uploaded[0]["id"])
        capture.context["requirements"] = {"output_spec": "150×150", "output_section_shape": "rectangle"}
        capture.save(update_fields=["context"])
        result = self.recognize(uploaded, {"product_spec_mm": "120×150"})
        self.assertEqual(result["recognition_status"], "rejected")
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(report["target_spec"], "150×150")
        self.assertEqual(report["values"]["product_spec_mm"], "")

    def test_changed_section_shape_checks_output_shape(self):
        for input_shape, output_shape, output_spec, actual_spec, status in [
            ("round", "rectangle", "150×150", "150×150", "accepted"),
            ("rectangle", "round", "Φ100", "Φ100", "accepted"),
            ("rectangle", "round", "Φ100", "100×100", "rejected"),
        ]:
            with self.subTest(output_spec=output_spec, actual_spec=actual_spec):
                uploaded = self.upload()
                capture = OutsourcingCapture.objects.get(pk=uploaded[0]["id"])
                capture.context["requirements"] = {
                    "input_section_shape": input_shape, "output_section_shape": output_shape,
                    "output_spec": output_spec,
                }
                capture.save(update_fields=["context"])
                result = self.recognize(uploaded, {"product_spec_mm": actual_spec})
                self.assertEqual(result["recognition_status"], status, result)
