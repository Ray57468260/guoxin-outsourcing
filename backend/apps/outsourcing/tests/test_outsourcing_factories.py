import uuid

from django.utils import timezone
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import (
    ProcessTrackingRecord, OutsourcingCapture, OutsourcingIngot,
    OutsourcingOrder, OutsourcingProcessFactory, OutsourcingRecord, ProcessingLot,
)
from ..outsourcing import DEMO_STEPS, seed_demo


class BatchProcessFactoryTests(APITestCase):
    def setUp(self):
        seed_demo()
        self.first_factory, self.second_factory = "测试加工厂甲", "测试加工厂乙"
        self.order = OutsourcingOrder.objects.create(code="WX-FACTORY-TEST", product="测试材料", material="316", customer="测试", steps=DEMO_STEPS, due_date="2026-10-30")
        self.items = [OutsourcingIngot.objects.create(code=f"FACTORY-{index}", order=self.order, furnace="TEST", produced_date="2026-10-17", factory=self.first_factory, initial_weight=1000, current_weight=1000) for index in range(3)]

    def assign(self, items, factory):
        return self.client.post("/api/outsourcing/assignments/", {"ingots": [{"id": str(item.pk), "version": item.version} for item in items], "factory": str(factory), "operator": "测试经办人"}, format="json")

    def complete(self, item, factory):
        capture = OutsourcingCapture.objects.create(ingot=item, version=item.version, mode="manual", fingerprint=str(uuid.uuid4()))
        return self.client.post("/api/outsourcing/records/", {"request_id": str(uuid.uuid4()), "ingot_id": str(item.pk), "version": item.version, "capture_id": str(capture.pk), "plate_code": item.code, "order_code": self.order.code, "process": DEMO_STEPS[item.completed_steps], "factory": str(factory), "output_weight": str(item.current_weight - 10), "operator": "测试工人"}, format="json")

    def test_selecting_one_material_assigns_all_ready_materials(self):
        original_version = self.items[1].version
        response = self.assign([self.items[0]], self.second_factory)
        self.assertEqual(response.status_code, 200, response.data)
        for item in self.items:
            item.refresh_from_db()
            self.assertEqual(item.factory, self.second_factory)
            self.assertEqual(len(item.assignments), 1)
            self.assertGreater(item.version, original_version)
        assignment = OutsourcingProcessFactory.objects.get(order=self.order, sequence=1)
        self.assertEqual(assignment.factory, self.second_factory)
        data = self.client.get("/api/outsourcing/workspace/", {"order": str(self.order.pk)}).data
        self.assertEqual(data["operation_tasks"][0]["factory"], self.second_factory)
        self.assertEqual(len(data["operation_tasks"][0]["ready_factories"]), 1)
        # 同一工序的其他材料版本也必须校验。
        self.items[1].version = original_version
        self.assertEqual(self.assign([self.items[1]], self.first_factory).status_code, 400)

    def test_different_steps_allow_different_factories_and_later_arrivals_follow_plan(self):
        self.assertEqual(self.complete(self.items[0], self.first_factory).status_code, 201)
        self.items[0].refresh_from_db()
        self.assertEqual(self.assign([self.items[0]], self.second_factory).status_code, 200)
        self.assertEqual(self.complete(self.items[1], self.first_factory).status_code, 201)
        self.items[1].refresh_from_db()
        self.assertEqual(self.items[1].factory, self.second_factory)
        self.items[2].refresh_from_db()
        self.assertEqual(self.items[2].factory, self.first_factory)
        self.assertEqual(self.complete(self.items[1], self.second_factory).status_code, 201)
        self.assertEqual(list(self.items[1].records.values_list("factory", flat=True)), [self.first_factory, self.second_factory])

    def test_single_and_batch_reporting_reject_another_factory(self):
        self.assertEqual(self.complete(self.items[0], self.first_factory).status_code, 201)
        response = self.complete(self.items[1], self.second_factory)
        self.assertEqual(response.status_code, 400, response.data)
        item = self.items[1]
        capture = OutsourcingCapture.objects.create(ingot=item, version=item.version, mode="demo", photo="test.png", fingerprint=str(uuid.uuid4()))
        response = self.client.post("/api/outsourcing/records/batch/", {"request_id": str(uuid.uuid4()), "ingot_id": str(item.pk), "version": item.version, "factory": str(self.second_factory), "operator": "测试工人", "items": [{"capture_id": str(capture.pk), "plate_code": item.code, "order_code": self.order.code, "process": "forging", "output_weight": "990", "watermark_at": "2026-10-17T10:00:00+08:00"}]}, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("订单工序记录", response.data["detail"])
        self.assertFalse(item.records.exists())
        item.refresh_from_db()
        self.assertEqual(item.completed_steps, 0)

    def test_uploaded_process_photos_do_not_lock_the_factory(self):
        self.assertEqual(self.assign([self.items[0]], self.first_factory).status_code, 200)
        OutsourcingCapture.objects.create(ingot=self.items[0], version=1, mode="screenshot", process="forging", process_pass=1, fingerprint=str(uuid.uuid4()))
        response = self.assign([self.items[1]], self.second_factory)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(OutsourcingProcessFactory.objects.get(order=self.order, sequence=1).factory, self.second_factory)

    def test_order_edit_corrects_factory_for_whole_process_with_photos(self):
        self.assertIsNone(self.order.production_order_id)
        url = f"/api/outsourcing/orders/{self.order.pk}/process-factories/"
        assignments = [{"sequence": sequence, "factory": str(self.second_factory) if sequence == 1 else ""}
                       for sequence in range(1, len(self.order.steps) + 1)]
        response = self.client.patch(url, {"assignments": assignments}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data[0]["factory"], str(self.second_factory))
        self.assertEqual(self.client.get(url).data[0]["factory"], str(self.second_factory))
        self.order.refresh_from_db()
        self.assertIsNone(self.order.production_order_id)
        for item in self.items:
            item.refresh_from_db()
            self.assertEqual(item.factory, self.second_factory)
            self.assertEqual(item.assignments, [])
            self.assertEqual(item.version, 1)

        capture = OutsourcingCapture.objects.create(ingot=self.items[0], version=1, mode="screenshot", process=DEMO_STEPS[0], process_pass=1,
            context={"factory": str(self.second_factory)}, fingerprint=str(uuid.uuid4()))
        assignments[0]["factory"] = str(self.first_factory)
        response = self.client.patch(url, {"assignments": assignments}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(OutsourcingProcessFactory.objects.get(order=self.order, sequence=1).factory, self.first_factory)
        capture.refresh_from_db()
        self.assertEqual(capture.context["factory"], self.first_factory)
        for item in self.items:
            item.refresh_from_db()
            self.assertEqual(item.factory, self.first_factory)
            self.assertEqual(item.assignments, [])

    def test_order_edit_updates_existing_records_lots_and_tracking_report(self):
        self.assertEqual(self.complete(self.items[0], self.first_factory).status_code, 201)
        record = OutsourcingRecord.objects.get(ingot=self.items[0], sequence=1)
        capture = record.capture
        capture.process = DEMO_STEPS[0]
        capture.process_pass = 1
        capture.context = {"factory": str(self.first_factory)}
        capture.save(update_fields=["process", "process_pass", "context"])
        report = ProcessTrackingRecord.objects.create(process="forging", ingot=self.items[0], process_pass=1,
            data={"factory": self.first_factory, "verified_data": {"fields": {"factory": self.first_factory}}})
        lot = ProcessingLot.objects.create(ingot=self.items[0], upload_group=uuid.uuid4(), sequence=1,
            process=DEMO_STEPS[0], factory=self.first_factory, quantity=1, target_quantity=3,
            performed_at=timezone.now(), revision="test")
        assignments = [{"sequence": sequence, "factory": str(self.second_factory) if sequence == 1 else ""}
                       for sequence in range(1, len(self.order.steps) + 1)]
        response = self.client.patch(f"/api/outsourcing/orders/{self.order.pk}/process-factories/",
            {"assignments": assignments}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        record.refresh_from_db()
        lot.refresh_from_db()
        capture.refresh_from_db()
        report.refresh_from_db()
        self.assertEqual(record.factory, self.second_factory)
        self.assertEqual(lot.factory, self.second_factory)
        self.assertEqual(capture.context["factory"], self.second_factory)
        self.assertEqual(report.data["factory"], self.second_factory)
        self.assertEqual(report.data["verified_data"]["fields"]["factory"], self.second_factory)

    def test_order_edit_accepts_direct_factory_name_text_input(self):
        assignments = [
            {"sequence": sequence, "factory": "江苏申源特钢有限公司" if sequence == 1 else ""}
            for sequence in range(1, len(self.order.steps) + 1)
        ]
        response = self.client.patch(
            f"/api/outsourcing/orders/{self.order.pk}/process-factories/",
            {"assignments": assignments},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data[0]["factory"], "江苏申源特钢有限公司")
        self.assertEqual(
            OutsourcingProcessFactory.objects.get(order=self.order, sequence=1).factory,
            "江苏申源特钢有限公司",
        )
        self.assertNotIn("factory_id", response.data[0])

    def test_demo_factory_is_unique_for_each_batch_process(self):
        data = self.client.get("/api/outsourcing/workspace/").data
        for task in data["operation_tasks"]:
            if task["order_id"] == str(self.order.pk):
                continue
            factories = set(OutsourcingRecord.objects.filter(ingot__order_id=task["order_id"], sequence=task["sequence"]).values_list("factory", flat=True))
            self.assertEqual(len(factories), 1)
            self.assertNotEqual(task["factory"], "待确认")

    def test_same_name_in_another_order_is_independent(self):
        other = OutsourcingOrder.objects.create(code="OTHER-FACTORY", steps=["forging"])
        OutsourcingProcessFactory.objects.create(order=other, sequence=1, factory=self.first_factory)
        rows = [{"sequence": i, "factory": "  新加工厂  " if i == 1 else ""} for i in range(1, len(self.order.steps) + 1)]
        response = self.client.patch(f"/api/outsourcing/orders/{self.order.pk}/process-factories/", {"assignments": rows}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data[0]["factory"], "新加工厂")
        self.assertEqual(other.process_factories.get().factory, self.first_factory)

    def test_invalid_names_are_rejected_without_partial_updates(self):
        url = f"/api/outsourcing/orders/{self.order.pk}/process-factories/"
        for invalid in [None, True, 12, [], "厂" * 121]:
            rows = [{"sequence": i, "factory": "新加工厂" if i == 1 else invalid if i == 2 else ""}
                    for i in range(1, len(self.order.steps) + 1)]
            response = self.client.patch(url, {"assignments": rows}, format="json")
            self.assertEqual(response.status_code, 400, response.data)
            self.assertFalse(self.order.process_factories.exists())
