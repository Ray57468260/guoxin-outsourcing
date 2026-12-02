import json
import shutil
import tempfile
import uuid
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import OutsourcingCapture, OutsourcingIngot, ProductionOperation, ProcessTrackingRecord
from ..processing.drawing import deformation, parse_spec
from ..outsourcing import demo_photo, seed_demo
from ..processing.prompts import prompt_snapshot


class DrawingTrackingTests(APITestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = tempfile.mkdtemp(prefix="drawing-test-")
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
        self.operation = ProductionOperation.objects.filter(process="cold-drawing").order_by("sequence").first()
        self.ingot = OutsourcingIngot.objects.filter(order__production_order=self.operation.production_order).first()
        self.ingot.completed_steps = self.operation.sequence - 1
        self.ingot.save(update_fields=["completed_steps"])
        self.requirements = {"input_section_shape": "rectangle", "output_section_shape": "rectangle", "input_spec": "42.5×35.5", "output_spec": "30×36", "quantity": "5", "quantity_unit": "根", "equipment": "拉拔机", "surface_requirement": "无明显裂纹"}
        self.set_requirements(self.requirements)
        scan = self.client.post("/api/outsourcing/mock-scan/", {"ingot_id": str(self.ingot.pk)}, format="json")
        self.token = scan.data["token"]
        self.blob = demo_photo(self.ingot, self.operation.sequence, "watermark")
        self.fields = {"section_shape": "rectangle", "width_mm": "30", "thickness_mm": "36", "quantity": "5", "quantity_unit": "根", "weight_kg": "280", "measured_at": "2026-10-17 08:00:00"}

    def set_requirements(self, values):
        return self.client.post(f"/api/outsourcing/operations/{self.operation.pk}/requirements/", values, format="json")

    def upload(self, count=2, session_id=None, token=None):
        body = {"scan_token": token or self.token, "session_id": str(session_id or uuid.uuid4()),
                "photos": [SimpleUploadedFile(f"photo-{index}.png", self.blob, "image/png") for index in range(count)]}
        return self.client.post("/api/outsourcing/screenshots/", body, format="multipart")

    def recognize(self, capture, fields=None, acceptable=True, issues=None, uncertain=None):
        with patch("apps.outsourcing.processing.recognition.DeepSeekClient") as factory:
            factory.return_value.chat.return_value = {"model": "deepseek-flash", "content": json.dumps({
                "quality": {"acceptable": acceptable, "issues": issues or [], "retake_hint": "请拍清尺子零点与工件端点"},
                "fields": self.fields if fields is None else fields, "sources": {"width_mm": "照片1刻度", "thickness_mm": "照片2刻度"}, "uncertain_fields": uncertain or []})}
            response = self.client.post(f"/api/outsourcing/screenshots/{capture['id']}/recognize/", {"scan_token": self.token}, format="json")
            self.messages = factory.return_value.chat.call_args.args[0] if factory.return_value.chat.called else None
            self.call_count = factory.return_value.chat.call_count
            return response

    def report(self):
        return self.client.get(f"/api/outsourcing/ingots/{self.ingot.pk}/operations/{self.operation.pk}/drawing-report/")

    def test_multi_photo_one_session_one_deepseek_call_and_new_upload_is_new_session(self):
        first = self.upload()
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(len(first.data["photos"]), 2)
        retry = self.upload(session_id=first.data["session_id"])
        self.assertEqual(retry.data["id"], first.data["id"])
        self.assertEqual(self.upload(count=1, session_id=first.data["session_id"]).status_code, 400)
        accepted = self.recognize(first.data)
        self.assertEqual(accepted.status_code, 200, accepted.data)
        self.assertEqual(accepted.data["recognition_status"], "accepted")
        self.assertEqual(self.call_count, 1)
        self.assertEqual(self.messages[0]["content"], prompt_snapshot("measurement")["system"])
        self.assertEqual(accepted.data["recognized"]["prompt_version"], "v2")
        self.assertEqual(sum(part["type"] == "image_url" for part in self.messages[1]["content"]), 2)
        for url in first.data["photos"].values():
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response["Location"].startswith("https://cos.test/"))
            response.close()
        second = self.upload()
        self.assertNotEqual(second.data["session_id"], first.data["session_id"])
        self.assertNotEqual(second.data["id"], first.data["id"])
        self.recognize(second.data)
        self.assertEqual(len(self.messages), 2)  # 新会话只有系统提示和本次图片，无历史对话。
        self.assertEqual(self.report().data["values"]["quantity"], "5")
        self.assertEqual(self.report().data["photo_count"], 4)
        self.assertEqual(self.report().data["session_count"], 2)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, self.operation.sequence - 1)

    def test_rejected_quality_and_wrong_dimensions_fail_but_partial_dimensions_pass(self):
        capture = self.upload().data
        response = self.recognize(capture, acceptable=False, issues=["端点被手遮挡"])
        self.assertEqual(response.data["recognition_status"], "rejected")
        self.assertIsNone(response.data["archived_at"])
        self.assertIn("端点被手遮挡", response.data["recognized"]["quality"]["issues"])
        second = self.upload().data
        response = self.recognize(second, fields={"width_mm": "30", "section_shape": "rectangle"})
        self.assertEqual(response.data["recognition_status"], "accepted")
        self.assertEqual(self.report().data["photo_count"], 2)
        self.assertEqual(response.data["archived_data"]["thickness_mm"], "")
        third = self.upload().data
        response = self.recognize(third, fields={**self.fields, "thickness_mm": "37"})
        self.assertEqual(response.data["recognition_status"], "rejected")

    def test_uncertain_reading_not_used_and_partial_reading_does_not_invent_spec(self):
        self.set_requirements({})
        capture = self.upload().data
        response = self.recognize(capture, fields={"measurement_mm": "36"}, uncertain=["measurement_mm"])
        self.assertEqual(response.data["recognition_status"], "rejected")
        capture = self.upload().data
        self.assertEqual(self.recognize(capture, fields={"width_mm": "36"}).data["recognition_status"], "accepted")
        report = self.report().data
        self.assertEqual(report["after_spec"], "")
        self.assertIsNone(report["deformation_percent"])
        self.assertEqual(report["values"]["quantity"], "")

    def test_requirement_snapshot_and_report_formula_and_html_escaping(self):
        capture = self.upload().data
        self.recognize(capture)
        self.set_requirements({**self.requirements, "output_spec": "29×36", "equipment": "<script>alert(1)</script>"})
        report = self.report().data
        self.assertEqual(report["requirements"]["output_spec"], "30×36")
        self.assertEqual(report["deformation_percent"], "28.42")
        self.assertIn("非前道实测", report["before_source"])
        self.assertEqual(report["after_spec"], "30×36")
        response = self.client.get(f"/api/outsourcing/ingots/{self.ingot.pk}/operations/{self.operation.pk}/drawing-report/?download=html")
        self.assertEqual(response.status_code, 200)
        self.assertIn("28.42%", response.content.decode())
        self.assertIn("attachment", response["Content-Disposition"])
        other = OutsourcingIngot.objects.exclude(order=self.ingot.order).first()
        self.assertEqual(self.client.get(f"/api/outsourcing/ingots/{other.pk}/operations/{self.operation.pk}/drawing-report/").status_code, 400)

    def test_previous_operation_actual_takes_priority_and_conflicts_block_calculation(self):
        previous = ProductionOperation.objects.get(production_order=self.operation.production_order, sequence=self.operation.sequence - 1)
        for value in ["40", "40"]:
            OutsourcingCapture.objects.create(ingot=self.ingot, operation=previous, version=1, mode="measurement", fingerprint=str(uuid.uuid4()),
                archived_at=timezone.now(), archived_data={"section_shape": "rectangle", "width_mm": value, "thickness_mm": "36"})
        self.recognize(self.upload().data)
        self.assertEqual(self.report().data["deformation_percent"], "25.00")
        OutsourcingCapture.objects.create(ingot=self.ingot, operation=previous, version=1, mode="measurement", fingerprint=str(uuid.uuid4()),
            archived_at=timezone.now(), archived_data={"section_shape": "rectangle", "width_mm": "41", "thickness_mm": "36"})
        self.assertIsNone(self.report().data["deformation_percent"])

    def test_formula_round_and_rectangle_and_invalid_requirements(self):
        self.assertEqual(deformation({"shape": "round", "dimensions": ["10"]}, {"shape": "round", "dimensions": ["8"]}), "36.00")
        self.assertIsNone(deformation({"shape": "round", "dimensions": ["8"]}, {"shape": "round", "dimensions": ["10"]}))
        self.assertIsNone(parse_spec("rectangle", "30"))
        for values in [{"output_section_shape": "tube"}, {"output_section_shape": "rectangle", "output_spec": "30"}, {"quantity": "NaN", "quantity_unit": "根"}, {"quantity": "1.5", "quantity_unit": "根"}]:
            self.assertEqual(self.set_requirements(values).status_code, 400)
        self.assertEqual(self.upload(count=9).status_code, 400)

    def test_requirements_save_independent_input_and_output_shapes(self):
        for input_shape, input_spec, output_shape, output_spec in [
            ("round", "Φ400", "rectangle", "150×150"),
            ("rectangle", "150×150", "round", "Φ100"),
        ]:
            with self.subTest(input_shape=input_shape):
                response = self.set_requirements({
                    "input_section_shape": input_shape, "input_spec": input_spec,
                    "output_section_shape": output_shape, "output_spec": output_spec,
                    "quantity": "6", "quantity_unit": "根",
                })
                self.assertEqual(response.status_code, 200, response.data)
                self.operation.refresh_from_db()
                saved = self.operation.requirements
                self.assertEqual(saved["input_section_shape"], input_shape)
                self.assertEqual(saved["output_section_shape"], output_shape)
                self.assertNotIn("section_shape", saved)
                self.assertEqual(saved["input_spec"], input_spec)
                self.assertEqual(saved["output_spec"], output_spec)
                self.assertEqual(response.data["requirements"], saved)

    def test_independent_shapes_and_empty_requirements_are_supported(self):
        self.operation.refresh_from_db()
        self.assertEqual(self.operation.requirements["input_section_shape"], "rectangle")
        self.assertEqual(self.operation.requirements["output_section_shape"], "rectangle")
        self.operation.requirements = self.requirements
        self.operation.save(update_fields=["requirements"])
        self.assertEqual(self.recognize(self.upload().data).data["recognition_status"], "accepted")
        self.assertEqual(self.report().data["deformation_percent"], "28.42")
        self.assertEqual(self.set_requirements({}).status_code, 200)

    def test_each_spec_is_validated_against_its_own_shape_without_overwriting(self):
        valid = {"input_section_shape": "round", "input_spec": "Φ400",
                 "output_section_shape": "rectangle", "output_spec": "150×150"}
        self.assertEqual(self.set_requirements(valid).status_code, 200)
        self.operation.refresh_from_db()
        saved = self.operation.requirements
        for change, message in [
            ({"input_spec": "400×400"}, "输入规格"),
            ({"output_spec": "Φ150"}, "目标输出规格"),
            ({"input_section_shape": "", "section_shape": "round"}, "输入截面"),
            ({"output_section_shape": "", "section_shape": "rectangle"}, "目标输出截面"),
            ({"input_section_shape": "tube"}, "截面"),
            ({"output_section_shape": []}, "格式"),
        ]:
            with self.subTest(change=change):
                response = self.set_requirements({**valid, **change})
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(message, response.data["detail"])
                self.operation.refresh_from_db()
                self.assertEqual(self.operation.requirements, saved)

    def test_changed_shape_snapshot_uses_input_for_before_and_output_for_measurement(self):
        self.set_requirements({"input_section_shape": "round", "input_spec": "Φ400",
                               "output_section_shape": "rectangle", "output_spec": "30×36"})
        capture = self.upload().data
        # 只给新字段的快照也必须可用，不能依赖兼容别名。
        stored = OutsourcingCapture.objects.get(pk=capture["id"])
        self.assertNotIn("section_shape", stored.context["requirements"])
        stored.save(update_fields=["context"])
        self.set_requirements(self.requirements)
        result = self.recognize(capture, fields={"width_mm": "30", "thickness_mm": "36"})
        self.assertEqual(result.data["recognition_status"], "accepted")
        report = self.report().data
        self.assertEqual(report["before_spec"], "Φ400")
        self.assertEqual(report["after_spec"], "30×36")
        self.assertIsNone(report["deformation_percent"])
        self.assertNotIn("warnings", report)

    def scan_drawing(self):
        from ..processing.passes import operation_pass
        self.number = operation_pass(self.operation)
        scan = self.client.post("/api/outsourcing/mock-scan/", {"ingot_id": str(self.ingot.pk), "process": "cold-drawing", "process_pass": self.number}, format="json")
        self.assertEqual(scan.status_code, 200, scan.data)
        self.token = scan.data["token"]
        self.pass_url = f"/api/outsourcing/ingots/{self.ingot.pk}/drawing-report/?process_pass={self.number}"

    def recognize_drawing(self, capture, fields, uncertain=None):
        with patch("apps.outsourcing.processing.recognition.DeepSeekClient") as factory:
            factory.return_value.chat.return_value = {"model": "deepseek-flash", "content": json.dumps({"fields": fields, "sources": {key: f"照片1实际记录 {value}" for key, value in fields.items()}, "uncertain_fields": uncertain or [], "quality": {"acceptable": True, "issues": []}})}
            result = self.client.post(f"/api/outsourcing/screenshots/{capture['id']}/recognize/", {"scan_token": self.token}, format="json")
            self.assertEqual(result.status_code, 200, result.data)
            self.messages = factory.return_value.chat.call_args.args[0]
            return result.data

    def test_pass_report_saved_automatically_with_partial_photos_and_reference_only(self):
        self.scan_drawing()
        first = self.upload().data
        record = ProcessTrackingRecord.objects.get(process="cold-drawing", ingot=self.ingot, process_pass=self.number)
        self.assertEqual(record.data["status"], "incomplete")
        result = self.recognize_drawing(first, {"section_shape": "rectangle", "width_mm": "30"})
        self.assertEqual(result["recognition_status"], "accepted")
        self.assertEqual(result["recognized"]["prompt_id"], "processing-drawing")
        self.assertEqual(result["recognized"]["prompt_version"], "v3")
        self.assertEqual(len(self.messages), 2)
        second = self.upload().data
        self.assertNotEqual(first["session_id"], second["session_id"])
        self.recognize_drawing(second, {"section_shape": "rectangle", "thickness_mm": "36", "weight_reading": "0.280", "weight_unit": "t", "quantity": 5, "quantity_unit": "根"})
        report = self.client.get(self.pass_url).data
        self.assertTrue(report["saved"])
        self.assertEqual(report["record_id"], str(record.pk))
        self.assertEqual(report["after_spec"], "30×36")
        self.assertEqual(report["values"]["weight_kg"], "280")
        self.assertIsNone(report["deformation_percent"])
        self.assertEqual(report["reference_deformation_percent"], "28.42")
        self.assertEqual(report["photo_count"], 4)
        self.assertNotIn("实际数量", report["missing_fields"])

    def test_upstream_thermal_spec_refreshes_persisted_drawing_and_conflicts_clear_result(self):
        self.scan_drawing()
        self.recognize_drawing(self.upload().data, {**self.fields, "weight_reading": 280, "weight_unit": "kg"})
        from ..processing.forging import refresh_record
        previous = ProductionOperation.objects.get(production_order=self.operation.production_order, sequence=self.operation.sequence - 1)
        for value, expected in [("40×36×1000", "25.00"), ("41×36×1000", None)]:
            capture = OutsourcingCapture.objects.create(ingot=self.ingot, operation=previous, version=1, mode="screenshot", fingerprint=str(uuid.uuid4()), archived_at=timezone.now(), archived_data={"product_spec_mm": value})
            refresh_record(capture)
            stored = ProcessTrackingRecord.objects.get(process="cold-drawing", ingot=self.ingot, process_pass=self.number)
            self.assertEqual(stored.data["deformation_percent"], expected)
            report = self.client.get(self.pass_url).data
            self.assertEqual(report["deformation_percent"], expected)
            if expected:
                self.assertEqual(report["before_spec"], "40×36")
                self.assertEqual(report["status"], "recorded")
                self.assertTrue(report["before_sources"]["width_mm"])

    def test_unknown_weight_unit_rejected_and_original_kept_in_saved_report(self):
        self.scan_drawing()
        capture = self.upload(count=1).data
        result = self.recognize_drawing(capture, {"weight_reading": "479", "weight_kg": "479"})
        self.assertEqual(result["recognition_status"], "rejected")
        report = self.client.get(self.pass_url).data
        self.assertTrue(report["saved"])
        self.assertEqual(report["photo_count"], 1)
        self.assertEqual(report["photos"][0]["status"], "rejected")
        self.assertEqual(report["values"]["weight_kg"], "")

    def test_new_prompt_is_pinned_and_partial_mismatch_is_rejected(self):
        self.scan_drawing()
        capture = self.upload().data
        saved = OutsourcingCapture.objects.get(pk=capture["id"])
        with patch("apps.outsourcing.processing.recognition.prompt_snapshot", side_effect=AssertionError("use snapshot")):
            result = self.recognize_drawing(capture, {"section_shape": "rectangle", "width_mm": "31"})
        self.assertEqual(self.messages[0]["content"], saved.context["recognition_prompt"]["system"])
        self.assertEqual(result["recognition_status"], "rejected")
        html = self.client.get(self.pass_url + "&download=html")
        self.assertEqual(html.status_code, 200)
        self.assertIn("已自动入库", html.content.decode())
