import json
import shutil
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import OutsourcingCapture, OutsourcingIngot, OutsourcingOrder
from ..outsourcing import demo_photo, seed_demo


class ProcessingPassTests(APITestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = tempfile.mkdtemp(prefix="processing-pass-")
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

    def scan(self, process, number=1, ingot=None):
        return self.client.post("/api/outsourcing/mock-scan/", {"ingot_id": str((ingot or self.ingot).pk), "process": process, "process_pass": number}, format="json")

    def upload(self, token, **extra):
        return self.client.post("/api/outsourcing/screenshots/", {"scan_token": token, "factory": str(self.ingot.factory), "photos": [SimpleUploadedFile("photo.png", self.photo, "image/png")], **extra}, format="multipart")

    def recognize(self, capture, token, fields):
        with patch("apps.outsourcing.processing.recognition.DeepSeekClient") as factory:
            factory.return_value.chat.return_value = {"model": "deepseek-flash", "content": json.dumps({"quality": {"acceptable": True, "issues": []}, "fields": fields, "sources": {key: f"照片1实际记录 {value}" for key, value in fields.items()}})}
            response = self.client.post(f"/api/outsourcing/screenshots/{capture['id']}/recognize/", {"scan_token": token}, format="json")
            self.messages = factory.return_value.chat.call_args.args[0] if factory.return_value.chat.called else None
            return response

    def test_standard_route_allows_supplemental_photos_but_rejects_second_pass(self):
        for process in ["forging", "hot-rolling", "annealing", "cold-drawing"]:
            with self.subTest(process=process):
                token = self.scan(process).data["token"]
                first = self.upload(token)
                second = self.upload(token)
                self.assertEqual(first.status_code, 201, first.data)
                self.assertEqual(second.status_code, 201, second.data)
                self.assertEqual(first.data["operation"], second.data["operation"])
                self.assertEqual(first.data["processing"], second.data["processing"])
                rejected = self.scan(process, 2)
                self.assertEqual(rejected.status_code, 400)
                self.assertIn("不在订单路线", rejected.data["detail"])

    def test_four_reports_can_preview_and_download_without_photos(self):
        from ..models import ProcessTrackingRecord
        for process, name, endpoint in [
            ("forging", "锻造", "forging"), ("hot-rolling", "热轧", "hot-rolling"),
            ("annealing", "固溶", "annealing"), ("cold-drawing", "拉拔", "drawing"),
        ]:
            with self.subTest(process=process):
                operation = self.ingot.order.production_order.operations.get(process=process)
                operation.requirements = {"equipment": "测试设备", "output_spec": "40×36"}
                operation.save(update_fields=["requirements"])
                url = f"/api/outsourcing/ingots/{self.ingot.pk}/{endpoint}-report/"
                response = self.client.get(url, {"process_pass": 1})
                self.assertEqual(response.status_code, 200, response.data)
                data = response.data
                self.assertEqual(data["title"], "工艺记录表")
                self.assertEqual(data["material_code"], self.ingot.code)
                self.assertEqual(data["factory"], self.ingot.factory)
                self.assertEqual(data["photo_count"], 0)
                self.assertFalse(data["saved"])
                self.assertTrue(data["missing_fields"])
                self.assertFalse(data["values"].get("weight_kg"))
                if process == "cold-drawing":
                    self.assertEqual(data["requirements"]["equipment"], "测试设备")
                    self.assertFalse(data["after_spec"])
                else:
                    self.assertEqual(data["equipment"], "测试设备")
                    self.assertEqual(data["target_spec"], "" if process == "annealing" else "40×36")
                    self.assertEqual(data["first_uploaded_at"], "")
                download = self.client.get(url, {"process_pass": 1, "download": "html"})
                self.assertEqual(download.status_code, 200)
                self.assertIn("工艺记录表", download.content.decode())
                self.assertEqual(self.client.get(url, {"process_pass": 2}).status_code, 400)
        self.assertFalse(OutsourcingCapture.objects.exists())
        self.assertFalse(ProcessTrackingRecord.objects.exists())

    def test_all_four_processes_available_independent_of_weight_route(self):
        self.ingot.completed_steps = len(self.ingot.order.steps)
        self.ingot.save(update_fields=["completed_steps"])
        for process in ["forging", "hot-rolling", "annealing", "cold-drawing"]:
            with self.subTest(process=process):
                scan = self.scan(process)
                self.assertEqual(scan.status_code, 200, scan.data)
                response = self.upload(scan.data["token"])
                self.assertEqual(response.status_code, 201, response.data)
                self.assertEqual(response.data["processing"]["process"], process)
                self.assertEqual(response.data["processing"]["process_pass"], 1)
                self.assertEqual(response.data["mode"], "measurement" if process == "cold-drawing" else "screenshot")
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, len(self.ingot.order.steps))
        self.assertEqual(self.ingot.current_weight, self.ingot.initial_weight)

    def test_reupload_same_pass_new_session_and_next_pass_separate(self):
        # 重复加工按实际路线定义，不通过照片数量推断。
        self.ingot.order.steps = ["hot-rolling", "hot-rolling", "cold-drawing", "cold-drawing"]
        self.ingot.order.save(update_fields=["steps"])
        for operation, process in zip(self.ingot.order.production_order.operations.all(), self.ingot.order.steps):
            operation.process = process
            operation.save(update_fields=["process"])
        token = self.scan("hot-rolling").data["token"]
        first = self.upload(token).data
        second = self.upload(token).data
        self.assertNotEqual(first["session_id"], second["session_id"])
        self.assertEqual(first["processing"], second["processing"])
        next_token = self.scan("hot-rolling", 2).data["token"]
        third = self.upload(next_token).data
        self.assertEqual(third["processing"]["process_pass"], 2)
        self.assertEqual(self.upload(token, process_pass=2).status_code, 400)
        self.assertEqual(self.upload(next_token, session_id=first["session_id"]).status_code, 400)
        self.assertEqual(self.recognize(first, next_token, {}).status_code, 400)

    def test_order_isolation_and_no_skipping_empty_passes(self):
        # 重复加工按实际路线定义，不通过照片数量推断。
        self.ingot.order.steps = ["hot-rolling", "hot-rolling", "cold-drawing", "cold-drawing"]
        self.ingot.order.save(update_fields=["steps"])
        for operation, process in zip(self.ingot.order.production_order.operations.all(), self.ingot.order.steps):
            operation.process = process
            operation.save(update_fields=["process"])
        self.assertEqual(self.scan("hot-rolling", 3).status_code, 400)
        self.assertEqual(self.scan("finishing").status_code, 400)
        for value in [0, -1, 1.5, True, 1001]:
            self.assertEqual(self.scan("forging", value).status_code, 400)
        token = self.scan("cold-drawing").data["token"]
        self.upload(token)
        other = OutsourcingIngot.objects.exclude(order=self.ingot.order).first()
        self.assertEqual(self.scan("cold-drawing", 3, other).status_code, 400)
        self.assertEqual(self.scan("cold-drawing", 2).status_code, 200)

    def test_legacy_thermal_prompt_records_temperature_and_weight(self):
        token = self.scan("annealing").data["token"]
        capture = self.upload(token).data
        from ..processing.prompts import prompt_snapshot
        saved = OutsourcingCapture.objects.get(pk=capture["id"])
        saved.context["recognition_prompt"] = prompt_snapshot("thermal")
        saved.save(update_fields=["context"])
        response = self.recognize(capture, token, {"query_start": "2026-08-31 04:07:10", "temperature": "975.53", "temperature_source": "光标Y轴值", "weight_kg": "280"})
        self.assertEqual(response.data["recognition_status"], "accepted")
        self.assertEqual(response.data["archived_data"]["weight_kg"], "280")
        self.assertEqual(response.data["recognized"]["prompt_version"], "v2")
        self.assertIn("weight_kg", self.messages[0]["content"])

    def test_drawing_reports_do_not_mix_passes_and_support_unlinked_order(self):
        order = OutsourcingOrder.objects.create(code="WX-TEST", customer="", product="测试", material="316", steps=["cold-drawing", "cold-drawing"], due_date="2026-12-01")
        self.ingot.order = order
        self.ingot.save(update_fields=["order"])
        for number, width in [(1, "40"), (2, "30")]:
            token = self.scan("cold-drawing", number).data["token"]
            capture = self.upload(token).data
            self.assertIsNone(capture["operation"])
            response = self.recognize(capture, token, {"section_shape": "rectangle", "width_mm": width, "thickness_mm": "36", "weight_kg": "280"})
            self.assertEqual(response.data["recognition_status"], "accepted")
        url = f"/api/outsourcing/ingots/{self.ingot.pk}/drawing-report/"
        result = self.client.get(url, {"process_pass": 2})
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["after_spec"], "30×36")
        self.assertEqual(result.data["before_spec"], "40×36")
        self.assertEqual(result.data["deformation_percent"], "25.00")
        self.assertEqual(result.data["photo_count"], 1)
        self.assertEqual(self.client.get(url, {"process_pass": 1}).data["after_spec"], "40×36")
