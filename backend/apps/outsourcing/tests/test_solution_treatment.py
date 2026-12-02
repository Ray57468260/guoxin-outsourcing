import json
import shutil
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import OutsourcingCapture, OutsourcingIngot, ProcessTrackingRecord
from ..outsourcing import demo_photo, seed_demo


class SolutionTreatmentTests(APITestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = tempfile.mkdtemp(prefix="solution-treatment-")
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
        self.url = f"/api/outsourcing/ingots/{self.ingot.pk}/annealing-report/"

    def upload(self, number=1, process="annealing", photo_count=1):
        scan = self.client.post("/api/outsourcing/mock-scan/", {"ingot_id": str(self.ingot.pk), "process": process, "process_pass": number}, format="json")
        self.assertEqual(scan.status_code, 200, scan.data)
        result = self.client.post("/api/outsourcing/screenshots/", {"scan_token": scan.data["token"], "photos": [SimpleUploadedFile(f"photo{i}.png", self.photo, "image/png") for i in range(photo_count)]}, format="multipart")
        self.assertEqual(result.status_code, 201, result.data)
        return result.data, scan.data["token"]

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

    def test_automatic_report_with_heating_duration_cooling_and_weight(self):
        original = (self.ingot.current_weight, self.ingot.completed_steps)
        first = self.upload(photo_count=2)
        record = ProcessTrackingRecord.objects.get(process="annealing", ingot=self.ingot)
        self.recognize(first, {"heating_temperature_c": 885, "hold_start": "2026-10-09 08:00:00", "hold_end": "2026-10-09 08:18:00", "cooling_method": "淬水"})
        self.assertEqual(len([item for item in self.messages[1]["content"] if item["type"] == "image_url"]), 2)
        second = self.upload()
        self.recognize(second, {"weight_reading": "0.479", "weight_unit": "t"})
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertTrue(report["saved"])
        self.assertEqual(report["record_id"], str(record.pk))
        self.assertEqual(report["status"], "recorded")
        self.assertEqual(report["values"]["heating_temperature_c"], "885")
        self.assertEqual(report["values"]["hold_minutes"], "18")
        self.assertEqual(report["values"]["cooling_method"], "淬水")
        self.assertEqual(report["values"]["weight_kg"], "479")
        self.assertNotIn("product_spec_mm", report["values"])
        self.assertNotEqual(first[0]["session_id"], second[0]["session_id"])
        self.assertEqual(report["photo_count"], 3)
        self.ingot.refresh_from_db()
        self.assertEqual((self.ingot.current_weight, self.ingot.completed_steps), original)
        html = self.client.get(self.url, {"process_pass": 1, "download": "html"}).content.decode()
        for label in ["工艺记录表", "GXCGC-GR-JL001", "加热温度", "保温时间", "冷却方式", "产出重量（kg）", "固溶后表面质量"]:
            self.assertIn(label, html)
        for label in ["初轧", "终轧", "初锻", "成品规格要求", "固溶后成品规格"]:
            self.assertNotIn(label, html)

    def test_requirements_do_not_need_dimensions_and_clear_legacy_dimensions(self):
        operation = self.ingot.order.production_order.operations.get(process="annealing")
        url = f"/api/outsourcing/operations/{operation.pk}/requirements/"
        operation.requirements = {"section_shape": "rectangle", "input_spec": "42.5×35.5"}
        operation.save(update_fields=["requirements"])
        for dimensions in [{}, {"section_shape": "rectangle", "input_section_shape": "rectangle",
                               "output_section_shape": "round", "input_spec": "旧规格",
                               "output_spec": "150×150"}]:
            with self.subTest(dimensions=dimensions):
                response = self.client.post(url, {**dimensions, "equipment": "固溶炉",
                    "quantity": "6", "quantity_unit": "根", "surface_requirement": "无明显裂纹"}, format="json")
                self.assertEqual(response.status_code, 200, response.data)
                operation.refresh_from_db()
                self.assertNotIn("section_shape", operation.requirements)
                for key in ["input_section_shape", "output_section_shape", "input_spec", "output_spec"]:
                    self.assertEqual(operation.requirements[key], "")
                self.assertEqual(operation.requirements["equipment"], "固溶炉")
                self.assertEqual(operation.requirements["quantity"], "6")
                self.assertEqual(operation.requirements["surface_requirement"], "无明显裂纹")
        response = self.client.post(url, {"quantity": "1.5", "quantity_unit": "根"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_legacy_dimension_requirement_does_not_reject_solution_measurements(self):
        uploaded = self.upload()
        capture = OutsourcingCapture.objects.get(pk=uploaded[0]["id"])
        capture.context["requirements"] = {"section_shape": "rectangle", "input_spec": "150×150",
                                           "output_spec": "150×150", "equipment": "固溶炉"}
        capture.save(update_fields=["context"])
        result = self.recognize(uploaded, {"heating_temperature_c": 885, "product_spec_mm": "42.5×35.5"})
        self.assertEqual(result["recognition_status"], "accepted", result)
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(report["input_spec"], "")
        self.assertEqual(report["target_spec"], "")
        self.assertEqual(report["equipment"], "固溶炉")

    def test_thermal_requirements_persist_and_remain_separate_from_actual_records(self):
        operation = self.ingot.order.production_order.operations.get(process="annealing")
        url = f"/api/outsourcing/operations/{operation.pk}/requirements/"
        requirements = {"heating_temperature_c": "985", "hold_minutes": "20", "cooling_method": "淬水"}
        response = self.client.post(url, requirements, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        operation.refresh_from_db()
        for key, value in requirements.items():
            self.assertEqual(operation.requirements[key], value)
        uploaded = self.upload()
        self.recognize(uploaded, {"heating_temperature_c": 980, "hold_minutes": 18, "cooling_method": "空冷"})
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(report["current_requirements"]["hold_minutes"], "20")
        self.assertEqual(report["values"]["hold_minutes"], "18")
        self.assertEqual(report["current_requirements"]["cooling_method"], "淬水")
        self.assertEqual(report["values"]["cooling_method"], "空冷")
        # 调整当前要求后，既有加工读数不被重写。
        requirements["hold_minutes"] = "25"
        self.assertEqual(self.client.post(url, requirements, format="json").status_code, 200)
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(report["current_requirements"]["hold_minutes"], "25")
        self.assertEqual(report["values"]["hold_minutes"], "18")
        html = self.client.get(self.url, {"process_pass": 1, "download": "html"})
        self.assertContains(html, "当前固溶工序要求")
        self.assertContains(html, "25 分钟")
        self.assertContains(html, "18 分钟")

    def test_invalid_thermal_requirements_raise_errors_without_saving(self):
        operation = self.ingot.order.production_order.operations.get(process="annealing")
        url = f"/api/outsourcing/operations/{operation.pk}/requirements/"
        previous = operation.requirements.copy()
        for invalid in [{"heating_temperature_c": "985℃"}, {"heating_temperature_c": "NaN"},
                        {"heating_temperature_c": True}, {"hold_minutes": -1}, {"hold_minutes": 0},
                        {"cooling_method": "淬水/空冷"}]:
            with self.subTest(invalid=invalid):
                response = self.client.post(url, invalid, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("detail", response.data)
                operation.refresh_from_db()
                self.assertEqual(operation.requirements, previous)

    def test_nonnumeric_weight_and_preprinted_cooling_options_not_actual_values(self):
        result = self.recognize(self.upload(), {"heating_temperature_c": 885, "weight_reading": "良好", "weight_unit": "kg", "cooling_method": "淬水/空冷"})
        self.assertEqual(result["recognition_status"], "accepted")
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(report["values"]["weight_kg"], "")
        self.assertEqual(report["values"]["surface_quality"], "")
        self.assertEqual(report["values"]["cooling_method"], "")
        self.assertIn("固溶后成品重量（kg）", report["missing_fields"])

    def test_cursor_and_uncertain_readings_rejected(self):
        result = self.recognize(self.upload(), {"heating_temperature_c": 975, "hold_minutes": 18}, {"heating_temperature_c": "照片1光标Y轴值"}, uncertain_fields=["hold_minutes"])
        self.assertEqual(result["recognition_status"], "rejected")
        report = self.client.get(self.url, {"process_pass": 1}).data
        self.assertEqual(report["values"]["heating_temperature_c"], "")
        self.assertEqual(report["values"]["hold_minutes"], "")

    def test_cooling_can_be_supplemented_without_temperature_photo(self):
        result = self.recognize(self.upload(), {"cooling_method": "空冷"})
        self.assertEqual(result["recognition_status"], "accepted")
        self.assertEqual(self.client.get(self.url, {"process_pass": 1}).data["values"]["cooling_method"], "空冷")

    def test_process_pass_isolation_and_prompt_snapshot(self):
        # 使用明确的重复路线验证多轮记录隔离。
        self.ingot.order.steps = ["forging", "hot-rolling", "annealing", "annealing"]
        self.ingot.order.save(update_fields=["steps"])
        for operation, process in zip(self.ingot.order.production_order.operations.all(), self.ingot.order.steps):
            operation.process = process
            operation.save(update_fields=["process"])
        self.recognize(self.upload(process="forging"), {"hold_temperature_c": 1160})
        first = self.upload()
        snapshot = OutsourcingCapture.objects.get(pk=first[0]["id"]).context["recognition_prompt"]
        with patch("apps.outsourcing.processing.recognition.prompt_snapshot", side_effect=AssertionError("use pinned template")):
            self.recognize(first, {"heating_temperature_c": 885})
        self.assertEqual(snapshot["id"], "processing-annealing")
        self.assertEqual(self.messages[0]["content"], snapshot["system"])
        self.recognize(self.upload(number=2), {"heating_temperature_c": 900})
        self.assertEqual(self.client.get(self.url, {"process_pass": 1}).data["values"]["heating_temperature_c"], "885")
        self.assertEqual(self.client.get(self.url, {"process_pass": 2}).data["values"]["heating_temperature_c"], "900")
