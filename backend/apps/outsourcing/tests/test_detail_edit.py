import json
import uuid
from datetime import date, datetime

import fitz
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import ProcessTrackingRecord, OutsourcingCapture, OutsourcingIngot, OutsourcingOrder, OutsourcingProcessFactory, OutsourcingRecord, ProductionOperation, ProductionOrder
from ..processing.forging import refresh_record
from ..outsourcing import capture_payload


@override_settings(STORAGES={"default": {"BACKEND": "common.testing.TestMemoryStorage"}})
class DetailEditTests(APITestCase):
    def setUp(self):
        processes = ["hot-rolling", "cold-drawing", "peeling", "finishing"]
        production = ProductionOrder.objects.create(code="EDIT-P", product="棒材", material="合金", batch="B", quantity=1000, due_date=date(2027, 1, 1))
        self.order = OutsourcingOrder.objects.create(code="EDIT-OUT", production_order=production, steps=processes)
        self.factory = "原加工厂"
        self.ingot = OutsourcingIngot.objects.create(order=self.order, factory=self.factory, code="EDIT-M", furnace="H", initial_weight=100, current_weight=80, completed_steps=2, version=3)
        with fitz.open() as document:
            document.new_page(width=100, height=100)
            self.image = document[0].get_pixmap().tobytes("png")
        self.captures = []
        for index, process in enumerate(processes, 1):
            operation = ProductionOperation.objects.create(production_order=production, sequence=index, process=process)
            OutsourcingProcessFactory.objects.create(order=self.order, sequence=index, factory=self.factory)
            if index > 2:
                continue
            capture = OutsourcingCapture.objects.create(ingot=self.ingot, operation=operation, process=process, process_pass=1,
                version=1, mode="screenshot" if index == 1 else "measurement", fingerprint=uuid.uuid4().hex,
                archived_at=timezone.now(), context={"source_document": {"page": index}, "factory": str(self.factory)},
                archived_data={"hold_temperature_c": "1160", "hold_minutes": "300", "product_spec_mm": "100×100", "weight_kg": "90"} if index == 1 else
                    {"section_shape": "rectangle", "width_mm": "90", "thickness_mm": "90", "weight_kg": "80"})
            capture.photo.save("source.png", SimpleUploadedFile("source.png", self.image), save=True)
            OutsourcingRecord.objects.create(ingot=self.ingot, sequence=index, process=process, operation=operation, capture=capture,
                factory=self.factory, input_weight=100 if index == 1 else 90, output_weight=90 if index == 1 else 80,
                request_id=uuid.uuid4(), operator="原人员", performed_at=timezone.make_aware(datetime(2026, 10, index)))
            self.captures.append(capture)
        for capture in self.captures:
            refresh_record(capture)

    def url(self, sequence=1, ingot=None):
        return f"/api/outsourcing/ingots/{(ingot or self.ingot).pk}/processes/{sequence}/"

    def edit_data(self, sequence=1, ingot=None):
        response = self.client.get(self.url(sequence, ingot))
        self.assertEqual(response.status_code, 200, response.data)
        source = response.data
        record = source["record"] or {}
        return {"revision": source["revision"], "factory": source["factory"], "actual_completed": source["actual_completed"],
                "performed_at": record.get("performed_at", ""), "input_weight": record.get("input_weight"),
                "output_weight": record.get("output_weight"), "operator": record.get("operator", ""),
                "note": record.get("note", ""), "values": source["values"],
                "removed_photo_ids": [photo["id"] for photo in source["photos"] if photo["removed"]]}

    def save(self, data, sequence=1, photo=False, ingot=None):
        body = {"payload": json.dumps(data)}
        if photo:
            body["photos"] = [SimpleUploadedFile("extra.png", self.image, "image/png")]
        return self.client.post(self.url(sequence, ingot), body, format="multipart")

    def test_edit_record_and_manual_values_updates_adjacent_input_and_preserves_on_refresh(self):
        data = self.edit_data()
        data.update(operator="核对人员", note="人工更正", output_weight="95")
        data["values"]["hold_temperature_c"] = "1150"
        result = self.save(data)
        self.assertEqual(result.status_code, 200, result.data)
        first = self.ingot.records.get(sequence=1)
        self.assertEqual(first.output_weight, 95)
        self.assertEqual(first.operator, "核对人员")
        self.assertEqual(self.ingot.records.get(sequence=2).input_weight, 95)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.current_weight, 80)
        self.captures[0].refresh_from_db()
        refresh_record(self.captures[0])
        report = ProcessTrackingRecord.objects.get(process="hot-rolling", ingot=self.ingot)
        self.assertEqual(report.data["values"]["hold_temperature_c"], "1150")
        self.assertEqual(report.data["field_origins"]["values.hold_temperature_c"]["kind"], "manual")
        self.assertEqual(self.captures[0].context["manual_edits"][0]["before"]["values"]["hold_temperature_c"], "1160")

    def test_editor_returns_readonly_order_route_factory_and_expected_input(self):
        first = self.client.get(self.url()).data
        self.assertEqual(first["expected_input_weight"], "100.000")
        self.assertEqual(first["factory"], self.factory)
        self.assertNotIn("available_factories", first)
        self.assertEqual([step["process"] for step in first["route"]], self.order.steps)
        self.assertEqual(self.client.get(self.url(3)).data["expected_input_weight"], "80.000")

    def test_saved_edit_fields_are_complete_in_preview_and_printable_report(self):
        from django.utils.html import escape

        for sequence, endpoint in [(1, "hot-rolling-report"), (2, "drawing-report")]:
            with self.subTest(process=endpoint):
                data = self.edit_data(sequence)
                data.update(operator="核对操作员", note="加工核对\n批号 <B-34>")
                data["values"].update(quantity="34", quantity_unit="根", weight_reading="90",
                    weight_unit="kg", weight_basis="net", material_text="B-34", surface_quality="无明显裂纹")
                if sequence == 1:
                    # 单侧起止时间也应显示，不能因另一侧未填而丢失。
                    data["values"].update(hold_start="2026-10-01T08:00:00+08:00", hold_end="")
                else:
                    data["output_weight"] = "90"  # 零损耗须保留，不显示为未记录。
                result = self.save(data, sequence)
                self.assertEqual(result.status_code, 200, result.data)
                self.captures[sequence - 1].refresh_from_db()
                refresh_record(self.captures[sequence - 1])

                url = f"/api/outsourcing/ingots/{self.ingot.pk}/{endpoint}/"
                preview = self.client.get(url, {"process_pass": 1})
                self.assertEqual(preview.status_code, 200, preview.data)
                fields = {field["key"]: field for group in preview.data["field_groups"]
                          for row in group["rows"] for field in row}
                detail = self.client.get(self.url(sequence)).data
                self.assertEqual(set(fields), set(detail["values"]) | {
                    "performed_at", "operator", "input_weight", "output_weight", "loss", "note"})
                for key in detail["values"]:
                    self.assertEqual(fields[key]["label"], detail["field_labels"][key])
                self.assertEqual(fields["quantity"]["value"], "34")
                self.assertEqual(fields["quantity_unit"]["value"], "根")
                self.assertEqual(fields["operator"]["value"], data["operator"])
                self.assertEqual(fields["note"]["value"], data["note"])
                self.assertEqual(fields["weight_unit"]["value"], "千克")
                self.assertEqual(fields["weight_basis"]["value"], "净重")
                if sequence == 1:
                    self.assertEqual(fields["hold_start"]["value"], data["values"]["hold_start"])
                    self.assertEqual(fields["hold_end"]["value"], "未记录")
                else:
                    self.assertEqual(fields["section_shape"]["value"], "矩形")
                    self.assertEqual(fields["loss"]["value"], "0.000")
                html = self.client.get(url, {"process_pass": 1, "download": "html"})
                self.assertEqual(html.status_code, 200)
                for field in fields.values():
                    self.assertContains(html, escape(field["label"]))
                    self.assertContains(html, escape(field["value"]))
                self.assertNotContains(html, "批号 <B-34>")

    def test_hot_rolling_editor_excludes_foreign_fields_and_preserves_archived_values(self):
        capture = self.captures[0]
        capture.archived_data.update({"heating_temperature_c": "", "cooling_method": "",
                                      "width_mm": "150", "legacy_note": "历史记录"})
        capture.save(update_fields=["archived_data"])
        detail = self.client.get(self.url()).data
        self.assertEqual(detail["values"]["hold_temperature_c"], "1160")
        self.assertIn("初轧", detail["field_labels"]["initial_temperature_c"])
        for key in ["heating_temperature_c", "cooling_method", "section_shape", "width_mm", "legacy_note"]:
            self.assertNotIn(key, detail["values"])
        self.assertTrue(set(detail["values"]).issubset(detail["field_labels"]))
        self.assertEqual(self.save(self.edit_data()).status_code, 200)
        capture.refresh_from_db()
        self.assertEqual(capture.archived_data["width_mm"], "150")
        self.assertEqual(capture.archived_data["legacy_note"], "历史记录")

    def test_drawing_editor_keeps_measurements_without_thermal_fields(self):
        detail = self.client.get(self.url(2)).data
        self.assertEqual(detail["values"]["section_shape"], "rectangle")
        self.assertEqual(detail["values"]["width_mm"], "90")
        for key in ["hold_temperature_c", "heating_temperature_c", "hold_minutes", "product_spec_mm"]:
            self.assertNotIn(key, detail["values"])

    def test_solution_editor_exposes_only_solution_fields_with_chinese_labels(self):
        self.order.steps = ["annealing", *self.order.steps[1:]]
        self.order.save(update_fields=["steps"])
        ProductionOperation.objects.filter(production_order=self.order.production_order, sequence=1).update(process="annealing")
        self.captures[0].process = "annealing"
        self.captures[0].archived_data.update({"heating_temperature_c": "985", "cooling_method": "淬水"})
        self.captures[0].save(update_fields=["process", "archived_data"])
        detail = self.client.get(self.url()).data
        self.assertEqual(detail["values"]["heating_temperature_c"], "985")
        self.assertEqual(detail["field_labels"]["heating_temperature_c"], "加热温度（℃）")
        self.assertEqual(detail["field_labels"]["cooling_method"], "冷却方式")
        for key in ["hold_temperature_c", "product_spec_mm", "initial_temperature_c", "section_shape", "width_mm"]:
            self.assertNotIn(key, detail["values"])

    def test_workspace_shows_entire_order_route_without_worker_submissions(self):
        from ..models import MaterialPhotoSubmission
        self.assertFalse(MaterialPhotoSubmission.objects.filter(ingot=self.ingot).exists())
        result = self.client.get("/api/outsourcing/workspace/")
        material = next(item for item in result.data["ingots"] if item["id"] == str(self.ingot.pk))
        route = material["process_route"]
        self.assertEqual([step["process"] for step in route], self.order.steps)
        self.assertEqual([step["status"] for step in route], ["已完成", "已完成", "待上报", "未开始"])
        self.assertEqual([step["photo_count"] for step in route], [1, 1, 0, 0])
        for step in route:
            detail = self.client.get(self.url(step["sequence"])).data
            self.assertEqual(detail["process"], step["process"])
            self.assertEqual(detail["actual_completed"], step["actual_completed"])
            self.assertEqual(detail["route"], route)

    def test_miniprogram_json_save_historical_record_keeps_progress_and_csrf(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient
        from apps.accounts.models import UserAccess

        user = get_user_model().objects.create_user(username="mini-editor")
        access = UserAccess.objects.create(user=user, role="operator", modules=["outsourcing"])
        client = APIClient(enforce_csrf_checks=True)
        data = self.edit_data()
        data.update(performed_at="2026-10-01", output_weight="95", note="小程序修改")
        body = {"payload": json.dumps(data)}
        self.assertEqual(client.post(self.url(), body, format="json").status_code, 401)
        client.force_login(user)
        csrf = client.get("/api/auth/session/").cookies["csrftoken"].value
        self.assertEqual(client.post(self.url(), body, format="json", HTTP_X_CSRFTOKEN=csrf).status_code, 403)
        access.role = "admin"
        access.save()
        self.assertEqual(client.post(self.url(), body, format="json").status_code, 403)
        response = client.post(self.url(), body, format="json", HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 200, response.data)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 2)
        self.assertEqual(self.ingot.records.get(sequence=2).input_weight, 95)
        self.assertEqual(response.data["record"]["note"], "小程序修改")
        self.assertEqual(client.post(self.url(), body, format="json", HTTP_X_CSRFTOKEN=csrf).status_code, 400)

    def test_latest_output_edit_recalculates_current_weight_and_analytics(self):
        data = self.edit_data(2)
        data["output_weight"] = "75"
        self.assertEqual(self.save(data, 2).status_code, 200)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.current_weight, 75)
        workspace = self.client.get("/api/outsourcing/workspace/").data
        self.assertEqual(workspace["summary"]["loss"], "25.000")

    def test_photos_can_be_removed_and_restored_without_deleting_files_or_values(self):
        before = self.client.get(self.url()).data
        data = self.edit_data()
        data["removed_photo_ids"] = [item["id"] for item in before["photos"]]
        self.assertEqual(self.save(data).status_code, 200)
        self.captures[0].refresh_from_db()
        self.assertEqual(capture_payload(self.captures[0])["photos"], {})
        self.assertTrue(self.captures[0].photo.storage.exists(self.captures[0].photo.name))
        report = ProcessTrackingRecord.objects.get(process="hot-rolling", ingot=self.ingot)
        self.assertEqual(report.data["photo_count"], 0)
        self.assertEqual(report.data["values"]["hold_temperature_c"], "1160")
        data = self.edit_data()
        data["removed_photo_ids"] = []
        self.assertEqual(self.save(data).status_code, 200)
        self.captures[0].refresh_from_db()
        self.assertEqual(len(capture_payload(self.captures[0])["photos"]), 1)

    def test_add_photos_to_future_process_does_not_mark_it_complete(self):
        data = self.edit_data(4)
        result = self.save(data, 4, photo=True)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(len(result.data["photos"]), 1)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 2)
        self.assertFalse(self.ingot.records.filter(sequence=4).exists())

    def test_new_photo_is_separate_from_original_document_and_not_marked_recognized(self):
        result = self.save(self.edit_data(), photo=True)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(len(result.data["photos"]), 2)
        added = OutsourcingCapture.objects.exclude(pk__in=[item.pk for item in self.captures]).get()
        self.assertIsNone(added.archived_at)
        self.assertTrue(added.context["manual_upload"])
        self.assertNotIn("source_document", added.context)
        self.assertEqual(added.recognition_status, "manual_saved")
        self.assertEqual(self.ingot.records.get(sequence=1).capture_id, self.captures[0].pk)
        self.assertEqual(ProcessTrackingRecord.objects.get(process="hot-rolling", ingot=self.ingot).data["values"]["hold_temperature_c"], "1160")

    def test_add_actual_record_requires_sequence_and_updates_material_progress(self):
        data = self.edit_data(4)
        data.update(actual_completed=True, performed_at="2026-10-04", input_weight="80", output_weight="70")
        self.assertEqual(self.save(data, 4).status_code, 400)
        data = self.edit_data(3)
        data.update(actual_completed=True, performed_at="2026-10-03", input_weight="80", output_weight="70")
        response = self.save(data, 3)
        self.assertEqual(response.status_code, 200, response.data)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 3)
        self.assertEqual(self.ingot.current_weight, 70)

    def test_editor_cannot_change_order_route_or_factory(self):
        replacement = "新热轧厂"
        for update in [{"factory": str(replacement)}, {"steps": ["cold-drawing"]},
                       {"process": "cold-drawing"}, {"sequence": 2}, {"process_pass": 2}]:
            with self.subTest(update=update):
                data = self.edit_data()
                data.update(update)
                result = self.save(data)
                self.assertEqual(result.status_code, 400, result.data)
        self.assertEqual(self.order.process_factories.get(sequence=1).factory, self.factory)
        self.assertEqual(self.ingot.records.get(sequence=1).factory, self.factory)
        self.ingot.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.ingot.version, 3)
        self.assertEqual(self.order.steps, ["hot-rolling", "cold-drawing", "peeling", "finishing"])

    def test_stale_editor_is_rejected_instead_of_overwriting_new_data(self):
        old = self.edit_data()
        self.assertEqual(self.save(old).status_code, 200)
        old["operator"] = "旧窗口"
        self.assertEqual(self.save(old).status_code, 400)
        self.assertEqual(self.ingot.records.get(sequence=1).operator, "原人员")

    def test_bad_weight_foreign_photo_invalid_values_and_future_time_are_atomic(self):
        for change in ["weight", "photo", "value", "time", "factory"]:
            data = self.edit_data()
            if change == "weight":
                data["output_weight"] = "110"
            elif change == "photo":
                data["removed_photo_ids"] = [f"{self.captures[1].pk}:watermark"]
            elif change == "value":
                data["values"]["hold_temperature_c"] = "无效"
            elif change == "factory":
                factory = "不匹配厂"
                data["factory"] = str(factory)
            else:
                data["performed_at"] = "2099-01-01"
            result = self.save(data, photo=True)
            self.assertEqual(result.status_code, 400, (change, result.data))
            self.ingot.refresh_from_db()
            self.assertEqual(self.ingot.version, 3)
            self.assertEqual(self.ingot.records.get(sequence=1).output_weight, 90)
        self.assertEqual(OutsourcingCapture.objects.count(), 2)

    def test_invalid_payload_and_out_of_route_sequence_return_validation_errors(self):
        self.assertEqual(self.client.get(self.url(5)).status_code, 400)
        for body in ["null", "[]", "invalid"]:
            self.assertEqual(self.client.post(self.url(), {"payload": body}, format="multipart").status_code, 400)
