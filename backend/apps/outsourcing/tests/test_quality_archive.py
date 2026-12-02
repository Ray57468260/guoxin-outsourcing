import uuid
from datetime import date
from decimal import Decimal

from django.utils import timezone
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import ProductionOrder, ProductionOperation, OutsourcingOrder, OutsourcingIngot, OutsourcingRecord, OutsourcingCapture
from ..outsourcing import total_weight, weight_difference


class QualityArchiveTests(APITestCase):
    def setUp(self):
        self.production = ProductionOrder.objects.create(code="ARCHIVE", product="方棒", material="316L", batch="HEAT", quantity=1000, due_date=date(2026, 11, 25), quality_file="quality_documents/source.pdf", quality_data={"order_code": "ARCHIVE", "quantity": 34})
        self.order = OutsourcingOrder.objects.create(code="ARCHIVE", customer="客户", product="方棒", material="316L", steps=["hot-rolling"], production_order=self.production)
        self.factory = "原件工厂"
        self.ingot = OutsourcingIngot.objects.create(code="HEAT", order=self.order, furnace="HEAT", factory=self.factory, initial_weight=None, current_weight=866, completed_steps=1)
        self.operation = ProductionOperation.objects.create(production_order=self.production, sequence=1, process="hot-rolling")
        self.record = OutsourcingRecord.objects.create(request_id=uuid.uuid4(), ingot=self.ingot, operation=self.operation, sequence=1, process="hot-rolling", factory=self.factory, input_weight=None, output_weight=None, operator="文件录入", performed_at=timezone.now())

    def test_missing_weights_preserve_completion_without_fabricating_loss(self):
        response = self.client.get("/api/outsourcing/workspace/")
        self.assertEqual(response.status_code, 200)
        data = response.data
        self.assertEqual(data["summary"]["finished_weight"], "866.000")
        self.assertEqual(data["summary"]["weight_completion_rate"], 100)
        for key in ["initial_weight", "loss", "loss_rate", "yield_rate"]:
            self.assertIsNone(data["summary"][key])
        self.assertIsNone(data["operation_tasks"][0]["output_weight"])
        self.assertIsNone(data["operation_tasks"][0]["loss"])
        self.assertEqual(data["operation_tasks"][0]["status"], "completed")
        self.assertEqual(data["ingots"][0]["quality_document"]["quantity"], 34)
        self.assertTrue(data["ingots"][0]["quality_document"]["url"].endswith("source.pdf"))
        self.assertIsNone(data["ingots"][0]["produced_date"])
        self.assertEqual(data["ingots"][0]["records"][0]["photos"], {})
        self.assertEqual(data["ingots"][0]["records"][0]["source"], "manual")

    def test_mixed_complete_and_incomplete_weights_do_not_hide_missing_values(self):
        OutsourcingIngot.objects.create(code="KNOWN", order=self.order, furnace="HEAT2", factory=self.factory, initial_weight=100, current_weight=95)
        data = self.client.get("/api/outsourcing/workspace/").data
        self.assertEqual(data["summary"]["retained_weight"], "961.000")
        self.assertIsNone(data["summary"]["loss"])
        self.assertIsNone(data["batches"][0]["completion_rate"])
        self.assertIsNone(data["operation_tasks"][0]["completion_rate"])

    def test_known_weight_statistics_are_unchanged(self):
        self.ingot.initial_weight = Decimal("1000")
        self.ingot.save()
        self.record.input_weight = Decimal("1000")
        self.record.output_weight = Decimal("866")
        self.record.save()
        data = self.client.get("/api/outsourcing/workspace/").data
        self.assertEqual(data["summary"]["loss"], "134.000")
        self.assertEqual(data["summary"]["yield_rate"], 86.6)
        self.assertEqual(data["operation_tasks"][0]["loss_rate"], 13.4)

    def test_unknown_is_distinct_from_zero(self):
        self.assertEqual(total_weight([]), Decimal("0"))
        self.assertIsNone(total_weight([Decimal("100"), None]))
        self.assertIsNone(weight_difference(None, Decimal("866")))

    def test_document_dates_do_not_invent_processing_time(self):
        capture = OutsourcingCapture.objects.create(ingot=self.ingot, version=1, mode="screenshot", fingerprint="archive-date", context={"source_document": {"page": 4}})
        self.record.capture = capture
        self.record.save()
        data = self.client.get("/api/outsourcing/workspace/").data
        self.assertEqual(data["ingots"][0]["records"][0]["performed_at"], timezone.localdate(self.record.performed_at).isoformat())
