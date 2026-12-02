import copy
import json
from unittest.mock import patch

import fitz
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.exceptions import ValidationError
from apps.accounts.testing import AdminAPITestCase as APITestCase

from common.deepseek_client import DeepSeekError
from ..models import ProcessTrackingRecord, OutsourcingCapture, OutsourcingIngot, OutsourcingOrder, OutsourcingRecord, ProductionOrder
from ..outsourcing import workspace
from ..pdf_import.validation import validate_entry


@override_settings(STORAGES={"default": {"BACKEND": "common.testing.TestMemoryStorage"}})
class PdfImportTests(APITestCase):
    def setUp(self):
        with fitz.open() as document:
            for number in range(1, 4):
                document.new_page().insert_text((40, 60), f"Actual order proof, page {number}")
            self.pdf = document.tobytes()
        self.draft = {
            "production": {"code": "PDF-P-OTHER", "customer": "另一客户", "product": "实测棒材", "material": "实际材质",
                           "batch": "HEAT-OTHER", "quantity": "500", "due_date": "2027-03-02"},
            "batch_code": "PDF-OUT-OTHER", "materials": [{"code": "PDF-M-1", "furnace": "HEAT-OTHER",
                "initial_weight": None, "current_weight": "80", "produced_date": None}],
            "operations": [], "quality_results": [{"label": "表面", "value": "原件合格", "page": 3}],
            "warnings": ["原件没有出厂重量"],
        }
        for sequence, process in enumerate(["hot-rolling", "hot-rolling", "peeling"], 1):
            self.draft["operations"].append({"process": process, "factory": "同一实际加工厂",
                "requirements": {"input_spec": "150×150", "output_spec": "40×30"},
                "records": [{"material_code": "PDF-M-1", "date": f"2026-10-{sequence:02d}",
                    "input_weight": None, "output_weight": None, "operator": "", "pages": [sequence],
                    "note": "实际加工记录", "values": {"hold_temperature_c": "1160", "hold_minutes": "300"}}]})

    def upload(self, blob=None):
        return SimpleUploadedFile("different-quality.pdf", blob or self.pdf, "application/pdf")

    def preview(self, draft=None):
        with patch("apps.outsourcing.pdf_import.recognition.DeepSeekClient") as client:
            client.return_value.config.model = "deepseek-flash"
            client.return_value.chat.return_value = {"content": json.dumps(draft or self.draft), "model": "deepseek-flash"}
            result = self.client.post("/api/outsourcing/pdf-import/preview/", {"quality_file": self.upload()}, format="multipart")
        return result

    def confirm(self, result, draft=None, blob=None):
        return self.client.post("/api/outsourcing/pdf-import/confirm/", {
            "quality_file": self.upload(blob),
            "payload": json.dumps({"token": result.data["token"], "draft": draft or result.data["draft"]}),
        }, format="multipart")

    def test_preview_really_calls_deepseek_with_original_text_and_all_pages_without_saving(self):
        with patch("apps.outsourcing.pdf_import.recognition.DeepSeekClient") as client:
            client.return_value.config.model = "deepseek-flash"
            client.return_value.chat.return_value = {"content": json.dumps(self.draft), "model": "deepseek-flash"}
            result = self.client.post("/api/outsourcing/pdf-import/preview/", {"quality_file": self.upload()}, format="multipart")
            self.assertEqual(result.status_code, 200, result.data)
            messages = client.return_value.chat.call_args.args[0]
            content = messages[1]["content"]
            self.assertIn("Actual order proof", content[0]["text"])
            self.assertEqual(sum(part["type"] == "image_url" for part in content), 3)
            self.assertEqual(result.data["draft"]["production"]["code"], "PDF-P-OTHER")
        self.assertFalse(ProductionOrder.objects.exists())
        self.assertFalse(OutsourcingCapture.objects.exists())

    def test_confirm_saves_actual_route_records_original_pages_and_verified_reports(self):
        result = self.confirm(self.preview())
        self.assertEqual(result.status_code, 201, result.data)
        order = OutsourcingOrder.objects.get()
        self.assertEqual(order.steps, ["hot-rolling", "hot-rolling", "peeling"])
        self.assertEqual(order.production_order.code, "PDF-P-OTHER")
        ingot = OutsourcingIngot.objects.get()
        self.assertEqual(ingot.completed_steps, 3)
        self.assertIsNone(ingot.initial_weight)
        self.assertEqual(ingot.current_weight, 80)
        self.assertEqual(OutsourcingRecord.objects.count(), 3)
        self.assertEqual(set(order.process_factories.values_list("factory", flat=True)), {"同一实际加工厂"})
        for record in ProcessTrackingRecord.objects.filter(process="hot-rolling"):
            self.assertEqual(record.data["values"]["hold_temperature_c"], "1160")
            self.assertEqual(record.data["field_origins"]["values.hold_temperature_c"]["kind"], "verified")
        capture = OutsourcingCapture.objects.order_by("operation__sequence").first()
        self.assertTrue(capture.photo.storage.exists(capture.photo.name))
        source = order.production_order.quality_data
        self.assertEqual(source["extraction"]["extracted"]["materials"][0]["initial_weight"], None)
        self.assertEqual(source["quality_results"][0]["value"], "原件合格")

    def test_review_changes_are_saved_separately_from_original_ai_extraction(self):
        preview = self.preview()
        corrected = copy.deepcopy(preview.data["draft"])
        corrected["operations"][0]["records"][0]["values"]["hold_temperature_c"] = "1150"
        result = self.confirm(preview, corrected)
        self.assertEqual(result.status_code, 201, result.data)
        source = ProductionOrder.objects.get().quality_data
        self.assertEqual(source["extraction"]["extracted"]["operations"][0]["records"][0]["values"]["hold_temperature_c"], "1160")
        self.assertEqual(ProcessTrackingRecord.objects.get(process="hot-rolling", process_pass=1).data["values"]["hold_temperature_c"], "1150")

    def test_solution_import_preserves_explicit_requirements_separately_from_actuals(self):
        operation = self.draft["operations"][0]
        operation["process"] = "annealing"
        operation["requirements"] = {"heating_temperature_c": "990", "hold_minutes": "20", "cooling_method": "淬水",
                                     "input_spec": "旧尺寸", "output_spec": "旧尺寸"}
        operation["records"][0]["values"] = {"heating_temperature_c": "985", "hold_minutes": "18", "cooling_method": "空冷"}
        response = self.confirm(self.preview())
        self.assertEqual(response.status_code, 201, response.data)
        operation = ProductionOrder.objects.get().operations.get(process="annealing")
        self.assertEqual(operation.requirements["heating_temperature_c"], "990")
        self.assertEqual(operation.requirements["hold_minutes"], "20")
        self.assertEqual(operation.requirements["cooling_method"], "淬水")
        self.assertEqual(operation.requirements["input_spec"], "")
        self.assertEqual(operation.requirements["output_spec"], "")
        capture = OutsourcingCapture.objects.get(operation=operation)
        self.assertEqual(capture.archived_data["heating_temperature_c"], "985")
        self.assertEqual(capture.archived_data["hold_minutes"], "18")

    def test_workspace_dates_follow_actual_records_and_ignore_unperformed_operations(self):
        self.draft["operations"][-1]["records"] = []
        self.assertEqual(self.confirm(self.preview()).status_code, 201)
        production = ProductionOrder.objects.get()
        production.quality_data["date_recognitions"] = [{"extracted": {"raw": "识别归档"}}]
        production.save(update_fields=["quality_data"])
        data = workspace()
        batch = data["batches"][0]
        self.assertEqual(batch["processing_started_on"], "2026-10-01")
        self.assertEqual(batch["last_processed_on"], "2026-10-02")
        self.assertEqual(batch["processing_dates"], ["2026-10-01", "2026-10-02"])
        tasks = data["operation_tasks"]
        self.assertEqual(tasks[0]["processing_dates"], ["2026-10-01"])
        self.assertEqual(tasks[1]["processing_dates"], ["2026-10-02"])
        self.assertEqual(tasks[2]["processing_dates"], [])
        self.assertIsNone(tasks[2]["processing_started_on"])
        self.assertEqual(data["ingots"][0]["processing_dates"], batch["processing_dates"])
        self.assertEqual(data["ingots"][0]["due_date"], "2027-03-02")
        self.assertNotIn("date_recognitions", data["ingots"][0]["quality_document"])

    def test_bad_token_changed_pdf_and_duplicate_import_cannot_overwrite_data(self):
        preview = self.preview()
        token = preview.data["token"]
        preview.data["token"] = "invalid"
        self.assertEqual(self.confirm(preview).status_code, 400)
        preview.data["token"] = token
        with fitz.open() as document:
            document.new_page()
            self.assertEqual(self.confirm(preview, blob=document.tobytes()).status_code, 400)
        self.assertEqual(self.confirm(preview).status_code, 201)
        self.assertEqual(self.confirm(preview).status_code, 400)
        self.assertEqual(ProductionOrder.objects.count(), 1)
        self.assertEqual(OutsourcingRecord.objects.count(), 3)

    def test_missing_route_and_dates_are_not_filled_with_defaults(self):
        for change in ["route", "date", "weight", "factory", "pages"]:
            draft = copy.deepcopy(self.draft)
            if change == "route":
                draft["operations"] = []
            elif change == "date":
                draft["production"]["due_date"] = None
            elif change == "weight":
                draft["materials"][0]["current_weight"] = None
            elif change == "factory":
                draft["operations"][0]["factory"] = ""
            else:
                draft["operations"][0]["records"][0]["pages"] = [4]
            result = self.confirm(self.preview(draft))
            self.assertEqual(result.status_code, 400, (change, result.data))
            self.assertFalse(ProductionOrder.objects.exists())

    def test_factory_name_is_recorded_without_supplier_capability_configuration(self):
        self.assertEqual(self.confirm(self.preview()).status_code, 201)
        self.assertEqual(set(OutsourcingOrder.objects.get().process_factories.values_list("factory", flat=True)), {"同一实际加工厂"})

    def test_planned_operations_without_records_do_not_mark_material_completed(self):
        draft = copy.deepcopy(self.draft)
        for operation in draft["operations"]:
            operation["records"] = []
        self.assertEqual(self.confirm(self.preview(draft)).status_code, 201)
        self.assertEqual(OutsourcingIngot.objects.get().completed_steps, 0)
        self.assertFalse(OutsourcingRecord.objects.exists())

    def test_pending_last_operation_is_kept_without_fabricating_completion(self):
        draft = copy.deepcopy(self.draft)
        draft["operations"][-1]["records"] = []
        result = self.confirm(self.preview(draft))
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(len(OutsourcingOrder.objects.get().steps), 3)
        self.assertEqual(OutsourcingIngot.objects.get().completed_steps, 2)
        self.assertEqual(OutsourcingRecord.objects.count(), 2)

    def test_furnace_chain_covering_every_step_is_fully_completed(self):
        draft = copy.deepcopy(self.draft)
        draft["materials"].append({"code": "PDF-M-2", "furnace": "HEAT-NEXT", "initial_weight": None, "current_weight": "70", "produced_date": None})
        draft["operations"][2]["records"][0]["material_code"] = "PDF-M-2"
        result = self.confirm(self.preview(draft))
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(set(OutsourcingIngot.objects.values_list("completed_steps", flat=True)), {3})
        data = workspace()
        self.assertEqual(data["batches"][0]["completed"], data["batches"][0]["count"])
        self.assertTrue(all(task["status"] == "completed" and task["completed"] == task["count"] for task in data["operation_tasks"]))
        self.assertTrue(all(item["status"] == "completed" for item in data["ingots"]))

    def test_units_are_normalized_without_losing_raw_model_output(self):
        draft = copy.deepcopy(self.draft)
        draft["operations"][0]["records"][0]["values"]["hold_temperature_c"] = "1150℃"
        draft["operations"][0]["records"][0]["values"].update({"section_shape": "rectangle", "width_mm": "120mm", "thickness_mm": "100mm"})
        preview = self.preview(draft)
        self.assertEqual(preview.data["draft"]["operations"][0]["records"][0]["values"]["hold_temperature_c"], "1150")
        self.assertEqual(self.confirm(preview).status_code, 201)
        self.assertEqual(ProcessTrackingRecord.objects.get(process="hot-rolling", process_pass=1).data["values"]["product_spec_mm"], "120×100")
        source = ProductionOrder.objects.get().quality_data["extraction"]["extracted"]
        self.assertEqual(source["operations"][0]["records"][0]["values"]["hold_temperature_c"], "1150℃")

    def test_late_failure_rolls_back_all_business_rows(self):
        preview = self.preview()
        with patch("apps.outsourcing.pdf_import.persistence.refresh_record", side_effect=RuntimeError("test rollback")):
            with self.assertRaises(RuntimeError):
                self.confirm(preview)
        self.assertFalse(ProductionOrder.objects.exists())
        self.assertFalse(OutsourcingIngot.objects.exists())
        self.assertFalse(OutsourcingRecord.objects.exists())
        self.assertFalse(OutsourcingCapture.objects.exists())
        self.assertFalse(OutsourcingOrder.objects.exists())

    def test_deepseek_failure_invalid_json_and_unreadable_pdf_do_not_fallback_to_sample(self):
        with patch("apps.outsourcing.pdf_import.recognition.DeepSeekClient") as client:
            client.return_value.config.model = "deepseek-flash"
            client.return_value.chat.side_effect = DeepSeekError("服务暂时不可用")
            response = self.client.post("/api/outsourcing/pdf-import/preview/", {"quality_file": self.upload()}, format="multipart")
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.data["detail"], "服务暂时不可用")
            client.return_value.chat.side_effect = None
            client.return_value.chat.return_value = {"content": "invalid", "model": "deepseek-flash"}
            self.assertEqual(self.client.post("/api/outsourcing/pdf-import/preview/", {"quality_file": self.upload()}, format="multipart").status_code, 400)
        self.assertEqual(self.client.post("/api/outsourcing/pdf-import/preview/", {"quality_file": self.upload(b"not pdf")}, format="multipart").status_code, 400)
        self.assertFalse(OutsourcingOrder.objects.exists())

    def test_invalid_input_shapes_return_validation_errors(self):
        for payload in ["[]", "null", "invalid"]:
            response = self.client.post("/api/outsourcing/pdf-import/confirm/", {"payload": payload, "quality_file": self.upload()}, format="multipart")
            self.assertEqual(response.status_code, 400)
        draft = copy.deepcopy(self.draft)
        draft["operations"][0]["records"][0]["material_code"] = []
        self.assertEqual(self.confirm(self.preview(draft)).status_code, 400)

    def test_import_limits_reject_oversized_materials_and_operations(self):
        for key, count in [("materials", 201), ("operations", 51)]:
            with self.subTest(key=key):
                draft = copy.deepcopy(self.draft)
                draft[key] = [copy.deepcopy(draft[key][0]) for _ in range(count)]
                with self.assertRaisesMessage(ValidationError, "200项材料和50道工序"):
                    validate_entry(draft, pages=3)
        response = self.client.post("/api/outsourcing/assignments/", {"ingots": [{}] * 201}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(OutsourcingOrder.objects.exists())

    def test_record_and_source_page_limits_are_preserved(self):
        for key, value, message in [
            ("records", [self.draft["operations"][0]["records"][0]] * 201, "超过200项"),
            ("pages", list(range(1, 22)), "原件页码"),
            ("pages", [22], "原件页码"),
        ]:
            with self.subTest(key=key, message=message):
                draft = copy.deepcopy(self.draft)
                operation = draft["operations"][0]
                target = operation if key == "records" else operation["records"][0]
                target[key] = value
                with self.assertRaisesMessage(ValidationError, message):
                    validate_entry(draft, pages=21)

    def test_long_source_and_truncated_model_output_are_rejected(self):
        with patch("apps.outsourcing.pdf_import.recognition.extract_pdf_bytes", return_value="原件证据" * 50000) as extract, \
             patch("apps.outsourcing.pdf_import.recognition.DeepSeekClient") as client:
            client.return_value.config.model = "deepseek-flash"
            response = self.client.post("/api/outsourcing/pdf-import/preview/", {"quality_file": self.upload()}, format="multipart")
            self.assertEqual(response.status_code, 400)
            client.return_value.chat.assert_not_called()
            extract.return_value = "原件证据"
            client.return_value.chat.return_value = {"finish_reason": "length"}
            response = self.client.post("/api/outsourcing/pdf-import/preview/", {"quality_file": self.upload()}, format="multipart")
            self.assertEqual(response.status_code, 400)
            self.assertIn("超出模型输出容量", response.data["detail"])
        self.assertFalse(ProductionOrder.objects.exists())
