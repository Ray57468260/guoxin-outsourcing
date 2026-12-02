import uuid
from datetime import date

import fitz
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import ProcessTrackingRecord, OutsourcingCapture, OutsourcingIngot, OutsourcingOrder, OutsourcingProcessFactory, OutsourcingRecord, ProductionOperation, ProductionOrder
from ..processing.forging import refresh_record
from ..outsourcing import workspace


@override_settings(DEBUG=True, STORAGES={"default": {"BACKEND": "common.testing.TestMemoryStorage"}})
class OutsourcingReviewFixTests(APITestCase):
    def setUp(self):
        self.production = ProductionOrder.objects.create(code="P-REVIEW", product="棒材", material="合金", batch="B", quantity=10000, due_date=date(2027, 1, 1))
        self.operations = [ProductionOperation.objects.create(production_order=self.production, sequence=index, process=process)
                           for index, process in enumerate(["hot-rolling", "cold-drawing"], 1)]
        self.order = OutsourcingOrder.objects.create(code="O-REVIEW", product="棒材", material="合金", steps=["hot-rolling", "cold-drawing"], production_order=self.production)
        self.factory = "轧制与拉拔厂"
        self.ingot = OutsourcingIngot.objects.create(code="M-REVIEW", order=self.order, furnace="H", factory=self.factory, initial_weight=100, current_weight=100)
        with fitz.open() as document:
            document.new_page(width=100, height=100)
            self.photo = document[0].get_pixmap().tobytes("png")

    def scan(self, process="hot-rolling", number=1):
        return self.client.post("/api/outsourcing/mock-scan/", {"ingot_id": str(self.ingot.pk), "process": process, "process_pass": number}, format="json")

    def upload(self, process="hot-rolling", **extra):
        token = self.scan(process).data["token"]
        return self.client.post("/api/outsourcing/screenshots/", {"scan_token": token, "factory": str(self.factory),
            "photo": SimpleUploadedFile("process.png", self.photo, "image/png"), **extra}, format="multipart")

    def test_normal_upload_preserves_verified_fields_and_reports_conflicts(self):
        report = ProcessTrackingRecord.objects.create(process="hot-rolling", ingot=self.ingot, process_pass=1, data={
            "source_document": {"page": 6}, "processing_date": "2026-09-27",
            "values": {"hold_temperature_c": "1160", "hold_minutes": "300"},
            "sources": {"hold_temperature_c": [{"evidence": "原件第6页，人工核对"}]},
        })
        uploaded = self.upload()
        self.assertEqual(uploaded.status_code, 201, uploaded.data)
        report.refresh_from_db()
        self.assertEqual(report.data["values"]["hold_temperature_c"], "1160")
        self.assertEqual(report.data["processing_date"], "2026-09-27")
        self.assertEqual(report.data["source_document"], {"page": 6})
        capture = OutsourcingCapture.objects.get(pk=uploaded.data["id"])
        capture.archived_at = timezone.now()
        capture.archived_data = {"hold_temperature_c": "900", "weight_kg": "95"}
        capture.save()
        refresh_record(capture)
        report.refresh_from_db()
        self.assertEqual(report.data["values"]["hold_temperature_c"], "1160")
        self.assertEqual(report.data["values"]["weight_kg"], "95")
        self.assertEqual(report.data["field_origins"]["values.hold_temperature_c"]["kind"], "verified")
        self.assertEqual(report.data["field_origins"]["values.weight_kg"]["kind"], "recognition")
        self.assertTrue(any(item["field"] == "values.hold_temperature_c" for item in report.data["conflicts"]))
        self.assertNotIn("warnings", report.data)

    def test_upstream_upload_preserves_verified_drawing_report(self):
        report = ProcessTrackingRecord.objects.create(process="cold-drawing", ingot=self.ingot, process_pass=1, data={"source_document": {"page": 13},
            "before_spec": "42.5×35.5", "after_spec": "30×36", "deformation_percent": "28.4", "values": {"surface_quality": "良好"}})
        upload = self.upload("cold-drawing")
        self.assertEqual(upload.status_code, 201, upload.data)
        self.assertEqual(self.upload().status_code, 201)
        report.refresh_from_db()
        self.assertEqual(report.data["deformation_percent"], "28.4")
        self.assertEqual(report.data["before_spec"], "42.5×35.5")
        self.assertEqual(report.data["values"]["surface_quality"], "良好")
        self.assertEqual(report.data["photo_count"], 1)

    def test_original_capture_recovers_provenance_lost_by_old_refresh(self):
        capture = OutsourcingCapture.objects.create(
            ingot=self.ingot, operation=self.operations[0], process="hot-rolling", process_pass=1,
            version=1, mode="screenshot", fingerprint="original-document", photo="original.png",
            context={"source_document": {"page": 6}}, archived_at=timezone.now(),
            archived_data={"hold_temperature_c": "1160"},
        )
        ProcessTrackingRecord.objects.create(process="hot-rolling", ingot=self.ingot, process_pass=1, data={"values": {}})
        refresh_record(capture)
        report = ProcessTrackingRecord.objects.get(process="hot-rolling", ingot=self.ingot, process_pass=1)
        self.assertEqual(report.data["values"]["hold_temperature_c"], "1160")
        self.assertEqual(report.data["field_origins"]["values.hold_temperature_c"]["kind"], "verified")
        self.assertEqual(report.data["source_document"]["documents"], [{"page": 6}])

    def test_unknown_factory_is_not_inferred_and_invalid_names_are_rejected(self):
        for options in [{"factory": ""}, {"factory": "厂" * 121}]:
            result = self.upload(**options)
            self.assertEqual(result.status_code, 400, result.data)
            self.assertFalse(OutsourcingCapture.objects.exists())
            self.assertFalse(OutsourcingProcessFactory.objects.exists())
        uploaded = self.upload()
        self.assertEqual(uploaded.status_code, 201, uploaded.data)
        self.assertEqual(uploaded.data["context"]["factory"], str(self.factory))
        self.assertEqual(self.scan().data["factory"], str(self.factory))

    def test_route_membership_and_pass_count_are_enforced(self):
        self.assertEqual(self.scan("forging").status_code, 400)
        self.assertEqual(self.scan(number=2).status_code, 400)
        self.order.steps = ["hot-rolling", "hot-rolling"]
        self.order.save()
        self.operations[1].process = "hot-rolling"
        self.operations[1].save()
        self.assertEqual(self.scan(number=2).status_code, 200)
        self.assertFalse(OutsourcingCapture.objects.exists())

    def test_rejected_upload_does_not_create_out_of_route_report(self):
        self.assertEqual(self.scan("peeling").status_code, 400)
        self.assertFalse(ProcessTrackingRecord.objects.filter(process="hot-rolling").exists())

    def test_workspace_query_count_stays_bounded_as_records_increase(self):
        def add(index):
            ingot = OutsourcingIngot.objects.create(code=f"M-{index}", order=self.order, furnace="H", factory=self.factory, initial_weight=100, current_weight=95, completed_steps=1)
            capture = OutsourcingCapture.objects.create(ingot=ingot, operation=self.operations[0], version=1, mode="screenshot", fingerprint=str(uuid.uuid4()), photo="not-read.png")
            OutsourcingRecord.objects.create(request_id=uuid.uuid4(), ingot=ingot, capture=capture, operation=self.operations[0], sequence=1,
                process="hot-rolling", factory=self.factory, input_weight=100, output_weight=95, operator="核对", performed_at=timezone.now())
        add(0)
        with CaptureQueriesContext(connection) as first:
            workspace()
        for index in range(1, 21):
            add(index)
        with CaptureQueriesContext(connection) as more:
            data = workspace()
        self.assertEqual(len(data["ingots"]), 22)
        self.assertLessEqual(len(more), len(first) + 2)

    def test_workspace_filters_materials_in_database(self):
        other = OutsourcingOrder.objects.create(code="OTHER", product="棒材", material="合金", steps=["hot-rolling"])
        OutsourcingIngot.objects.create(code="OTHER-M", order=other, factory=self.factory, initial_weight=100, current_weight=100)
        data = workspace(str(self.order.pk))
        self.assertEqual([item["id"] for item in data["ingots"]], [str(self.ingot.pk)])
