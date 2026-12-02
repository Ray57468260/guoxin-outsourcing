import json
from datetime import date

import fitz
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import OutsourcingIngot, OutsourcingOrder, ProductionOperation, ProductionOrder


@override_settings(STORAGES={"default": {"BACKEND": "common.testing.TestMemoryStorage"}})
class OrderEntryTests(APITestCase):
    def setUp(self):
        self.production = ProductionOrder.objects.create(code="REAL-P", customer="实际客户", product="棒材", material="合金", batch="B", quantity=1000, due_date=date(2027, 1, 1))
        for index, process in enumerate(["hot-rolling", "hot-rolling", "peeling"], 1):
            ProductionOperation.objects.create(production_order=self.production, sequence=index, process=process)
        self.factory = "热轧厂"
        self.payload = {"code": "REAL-OUT", "production_order_id": str(self.production.pk),
            "factories": [{"sequence": 1, "factory": str(self.factory)}],
            "materials": [{"code": "HEAT-A", "furnace": "A", "initial_weight": "100"}, {"code": "HEAT-B", "furnace": "B", "initial_weight": "200"}]}

    def create(self, payload=None, pdf=None):
        body = {"payload": json.dumps(payload or self.payload)}
        if pdf:
            body["quality_file"] = pdf
        return self.client.post("/api/outsourcing/batches/", body, format="multipart")

    def pdf(self):
        with fitz.open() as document:
            document.new_page()
            return SimpleUploadedFile("original.pdf", document.tobytes(), "application/pdf")

    def test_real_batch_materials_route_and_original_pdf_can_be_entered(self):
        result = self.create(pdf=self.pdf())
        self.assertEqual(result.status_code, 201, result.data)
        order = OutsourcingOrder.objects.get()
        self.assertEqual(order.steps, ["hot-rolling", "hot-rolling", "peeling"])
        self.assertEqual(order.ingots.count(), 2)
        self.assertEqual(order.process_factories.get(sequence=1).factory, self.factory)
        self.production.refresh_from_db()
        self.assertTrue(self.production.quality_file.storage.exists(self.production.quality_file.name))
        self.assertEqual(self.production.quality_data["page_count"], 1)
        self.assertNotIn("weight_kg", self.production.quality_data)
        workspace = self.client.get("/api/outsourcing/workspace/", {"order": result.data["id"]}).data
        self.assertEqual(len(workspace["operation_tasks"]), 3)
        self.assertEqual(workspace["summary"]["initial_weight"], "300.000")
        self.assertEqual(workspace["ingots"][0]["records"], [])

    def test_duplicate_material_numbers_roll_back_batch(self):
        self.payload["materials"][1]["code"] = "HEAT-A"
        result = self.create(pdf=self.pdf())
        self.assertEqual(result.status_code, 400)
        self.assertFalse(OutsourcingOrder.objects.exists())
        self.assertFalse(OutsourcingIngot.objects.exists())
        self.production.refresh_from_db()
        self.assertFalse(self.production.quality_file)

    def test_weight_capacity_counts_all_batches_of_the_production_order(self):
        self.assertEqual(self.create().status_code, 201)
        self.payload["code"] = "REAL-OUT-2"
        self.payload["materials"] = [{"code": "HEAT-C", "furnace": "C", "initial_weight": "701"}]
        self.assertEqual(self.create().status_code, 400)
        self.payload["materials"][0]["initial_weight"] = "700"
        self.assertEqual(self.create().status_code, 201)

    def test_missing_or_invalid_first_factory_name_is_rejected(self):
        self.payload["factories"] = []
        self.assertEqual(self.create().status_code, 400)
        factory = "过长名称" * 31
        self.payload["factories"] = [{"sequence": 1, "factory": str(factory)}]
        self.assertEqual(self.create().status_code, 400)
        self.assertFalse(OutsourcingOrder.objects.exists())

    def test_invalid_pdf_and_replacing_existing_original_are_rejected(self):
        invalid = SimpleUploadedFile("source.pdf", b"not a pdf", "application/pdf")
        self.assertEqual(self.create(pdf=invalid).status_code, 400)
        self.assertFalse(OutsourcingOrder.objects.exists())
        self.assertEqual(self.create(pdf=self.pdf()).status_code, 201)
        self.payload["code"] = "NEW-BATCH"
        self.payload["materials"][0]["code"] = "NEW-A"
        self.payload["materials"][1]["code"] = "NEW-B"
        self.assertEqual(self.create(pdf=self.pdf()).status_code, 400)
        self.assertEqual(OutsourcingOrder.objects.count(), 1)

    def test_supplier_library_creation_is_no_longer_available(self):
        result = self.client.post("/api/outsourcing/factories/", {"name": "独立扒皮厂", "processes": ["peeling"]}, format="json")
        self.assertEqual(result.status_code, 404)
        self.assertEqual(self.create().status_code, 201)
        self.assertEqual(OutsourcingOrder.objects.get().process_factories.get(sequence=1).factory, "热轧厂")

    def test_invalid_request_shapes_do_not_return_server_errors(self):
        urls = [
            "/api/outsourcing/batches/",
            "/api/outsourcing/pdf-import/confirm/",
            "/api/outsourcing/ingots/00000000-0000-0000-0000-000000000001/processes/1/",
        ]
        for url in urls:
            for payload in ["not-json", "[]", "null", "1"]:
                with self.subTest(url=url, payload=payload):
                    response = self.client.post(url, {"payload": payload}, format="multipart")
                    self.assertEqual(response.status_code, 400)
                    self.assertIn("detail", response.data)
        self.assertFalse(OutsourcingOrder.objects.exists())

    def test_production_route_supports_repeated_and_non_default_processes(self):
        result = self.client.post("/api/outsourcing/production-orders/", {"code": "CUSTOM", "customer": "客户", "product": "棒材", "material": "合金",
            "batch": "CUSTOM", "quantity": "100", "due_date": "2027-01-01", "processes": ["peeling", "hot-rolling", "hot-rolling"]}, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual([item["process"] for item in result.data["operations"]], ["peeling", "hot-rolling", "hot-rolling"])
