import shutil
import tempfile
import uuid
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from apps.accounts.testing import AdminAPITestCase as APITestCase

from ..models import OutsourcingCapture, OutsourcingIngot, OutsourcingOrder, OutsourcingProcessFactory, OutsourcingRecord, ProductionOperation, ProductionOrder
from ..outsourcing import DEMO_STEPS, PHOTO_KINDS, demo_photo, seed_demo


class OutsourcingTests(APITestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = tempfile.mkdtemp(prefix="outsourcing-tests-")
        cls.settings_override = override_settings(MEDIA_ROOT=cls.media)
        cls.settings_override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.settings_override.disable()
        shutil.rmtree(cls.media)

    @classmethod
    def setUpTestData(cls):
        seed_demo()

    def setUp(self):
        self.ingot = OutsourcingIngot.objects.select_related("order").get(code="VAR-01-20261017-11")
        self.watermark_blobs = {}

    def use_legacy_repeated_route(self):
        # 重复工序的兼容性测试使用独立旧路线，不依赖当前演示模板。
        order = self.ingot.order
        order.steps = ["forging", "forging", "annealing", "finishing"]
        order.save(update_fields=["steps"])
        for sequence, process in enumerate(order.steps, 1):
            order.production_order.operations.filter(sequence=sequence).update(process=process)
            OutsourcingRecord.objects.filter(ingot__order=order, sequence=sequence).update(process=process)

    def capture(self, ingot=None, mode="demo", expected=201, photos_from=None):
        ingot = ingot or self.ingot
        source = photos_from or ingot
        body = {"ingot_id": str(ingot.pk), "mode": mode}
        for kind in PHOTO_KINDS:
            body[f"{kind}_photo"] = SimpleUploadedFile(f"{kind}.png", demo_photo(source, source.completed_steps + 1, kind), content_type="image/png")
        response = self.client.post("/api/outsourcing/captures/", body, format="multipart")
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def record_body(self, capture, ingot=None):
        ingot = ingot or self.ingot
        return {
            "request_id": str(uuid.uuid4()), "ingot_id": str(ingot.pk), "version": ingot.version,
            "capture_id": capture["id"], "plate_code": ingot.code, "order_code": ingot.order.code,
            "process": ingot.order.steps[ingot.completed_steps], "factory": str(ingot.factory),
            "output_weight": capture["recognized"].get("output_weight", str(ingot.current_weight - 10)), "operator": "测试工人",
        }

    def test_demo_uses_four_single_pass_operations_and_capable_factories(self):
        data = self.client.get("/api/outsourcing/workspace/").data
        self.assertNotIn("default_steps", data)
        for order in OutsourcingOrder.objects.filter(is_demo=True):
            self.assertEqual(order.steps, DEMO_STEPS)
            self.assertEqual(list(order.production_order.operations.values_list("process", flat=True)), DEMO_STEPS)
            for ingot in order.ingots.all():
                self.assertTrue(ingot.factory)
                for record in ingot.records.select_related("operation"):
                    self.assertEqual(record.process, DEMO_STEPS[record.sequence - 1])
                    self.assertEqual(record.operation.process, record.process)

    def test_production_order_requires_explicit_route(self):
        body = self.production_body()
        body.pop("processes")
        response = self.client.post("/api/outsourcing/production-orders/", body, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(ProductionOrder.objects.filter(code=body["code"]).exists())

    def test_production_order_requires_explicit_weight(self):
        for value in [None, "", 0]:
            body = self.production_body(quantity=value)
            response = self.client.post("/api/outsourcing/production-orders/", body, format="json")
            self.assertEqual(response.status_code, 400, response.data)
            self.assertFalse(ProductionOrder.objects.filter(code=body["code"]).exists())

    def test_seed_idempotent_and_does_not_reset_processing(self):
        response = self.client.post("/api/outsourcing/demo/", {}, format="json")
        self.assertFalse(response.data["created"])
        self.assertEqual(OutsourcingIngot.objects.count(), 20)
        body = self.record_body(self.capture())
        self.assertEqual(self.client.post("/api/outsourcing/records/", body, format="json").status_code, 201)
        self.client.post("/api/outsourcing/demo/", {}, format="json")
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 1)

    def test_workspace_mass_balance_and_completed_cohort(self):
        response = self.client.get("/api/outsourcing/workspace/")
        self.assertEqual(response.status_code, 200)
        data = response.data
        summary = data["summary"]
        self.assertEqual(summary["count"], 20)
        self.assertEqual(summary["completed"], 5)
        self.assertEqual(summary["high_loss_count"], 1)
        self.assertEqual(Decimal(summary["initial_weight"]), Decimal(summary["in_process_weight"]) + Decimal(summary["finished_weight"]) + Decimal(summary["loss"]))
        self.assertEqual(Decimal(str(data["mass_funnel"][0]["value"])), Decimal(summary["finished_initial"]))
        self.assertEqual(Decimal(str(data["mass_funnel"][-1]["value"])), Decimal(summary["finished_weight"]))
        self.assertLess(data["mass_funnel"][0]["value"], float(summary["initial_weight"]))
        self.assertEqual(data["progress_funnel"][0]["value"], 20)
        self.assertEqual(data["progress_funnel"][-1]["value"], 5)
        total_losses = sum((Decimal(row["loss"]) for row in data["loss_by_process"]), Decimal(0))
        self.assertEqual(total_losses, Decimal(summary["loss"]))
        for order in data["order_progress"]:
            self.assertEqual(sum(order["stages"]), order["count"])

    def test_order_scope_and_invalid_order(self):
        data = self.client.get(f"/api/outsourcing/workspace/?order={self.ingot.order_id}").data
        self.assertEqual(data["summary"]["count"], 12)
        self.assertTrue(all(row["order_id"] == str(self.ingot.order_id) for row in data["ingots"]))
        self.assertEqual(len(data["order_progress"]), 1)
        for value in ["bad-id", str(uuid.uuid4())]:
            response = self.client.get(f"/api/outsourcing/workspace/?order={value}")
            self.assertEqual(response.status_code, 400)
            self.assertIn("detail", response.data)

    def test_batch_and_task_weights_balance_without_counting_output_as_inventory(self):
        data = self.client.get("/api/outsourcing/workspace/").data
        self.assertEqual(len(data["batches"]), 2)
        self.assertEqual(len(data["operation_tasks"]), 8)
        for batch in data["batches"]:
            tasks = [task for task in data["operation_tasks"] if task["order_id"] == batch["id"]]
            self.assertEqual(Decimal(batch["initial_weight"]), sum((Decimal(batch[key]) for key in ["waiting_weight", "processing_weight", "finished_weight", "loss"]), Decimal(0)))
            ready = sum((Decimal(task["ready_weight"]) for task in tasks), Decimal(0))
            self.assertEqual(ready, Decimal(batch["unfinished_weight"]))
            for task in tasks:
                self.assertEqual(task["completed"] + task["ready_count"] + task["not_arrived_count"], batch["count"])
                self.assertEqual(Decimal(task["input_weight"]), Decimal(task["output_weight"]) + Decimal(task["loss"]))
                self.assertEqual(sum((Decimal(factory["weight"]) for factory in task["ready_factories"]), Decimal(0)), Decimal(task["ready_weight"]))
        self.assertEqual(sum((Decimal(batch["loss"]) for batch in data["batches"]), Decimal(0)), Decimal(data["summary"]["loss"]))
        self.assertEqual(sum((Decimal(task["loss"]) for task in data["operation_tasks"]), Decimal(0)), Decimal(data["summary"]["loss"]))

    def test_tasks_keep_repeated_operations_and_weighted_completion(self):
        self.use_legacy_repeated_route()
        data = self.client.get(f"/api/outsourcing/workspace/?order={self.ingot.order_id}").data
        self.assertEqual(len(data["batches"]), 1)
        tasks = data["operation_tasks"]
        self.assertEqual([task["sequence"] for task in tasks], [1, 2, 3, 4])
        self.assertEqual(tasks[0]["process"], tasks[1]["process"])
        self.assertNotEqual(tasks[0]["id"], tasks[1]["id"])
        self.assertNotEqual(tasks[0]["operation_id"], tasks[1]["operation_id"])
        items = list(OutsourcingIngot.objects.filter(order=self.ingot.order))
        total = sum((item.initial_weight for item in items), Decimal(0))
        for task in tasks:
            done = sum((item.initial_weight for item in items if item.completed_steps >= task["sequence"]), Decimal(0))
            expected = float((done / total * 100).quantize(Decimal(".01")))
            self.assertEqual(task["completion_rate"], expected)
        batch = data["batches"][0]
        finished = sum((item.initial_weight for item in items if item.completed_steps == 4), Decimal(0))
        self.assertEqual(batch["completion_rate"], float((finished / total * 100).quantize(Decimal(".01"))))
        self.assertNotEqual(batch["completion_rate"], round(batch["completed"] / batch["count"] * 100, 2))

    def test_current_factory_transfer_does_not_reassign_historical_task_output(self):
        item = OutsourcingIngot.objects.filter(completed_steps__gt=0, completed_steps__lt=4).first()
        record = item.records.first()
        factory = "转派后的加工厂"
        response = self.client.post("/api/outsourcing/assignments/", {"factory": str(factory), "operator": "测试经办人", "ingots": [{"id": str(item.pk), "version": item.version}]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        data = self.client.get(f"/api/outsourcing/workspace/?order={item.order_id}").data
        previous = next(task for task in data["operation_tasks"] if task["sequence"] == record.sequence)
        self.assertIn(record.factory, previous["processed_factories"])
        ready = next(task for task in data["operation_tasks"] if task["sequence"] == item.completed_steps + 1)
        self.assertTrue(all(entry["name"] == factory for entry in ready["ready_factories"]))
        record.refresh_from_db()
        self.assertNotEqual(record.factory, factory)

    def test_no_completed_material_has_no_batch_or_task_yield(self):
        order = OutsourcingOrder.objects.create(code="WX-WAITING", customer="测试", product="测试锻坯", material="316", steps=["forging", "forging"], due_date=self.ingot.order.due_date)
        OutsourcingIngot.objects.create(code="WAITING-1", order=order, furnace="VAR-TEST", produced_date=self.ingot.produced_date, factory=self.ingot.factory, initial_weight=1000, current_weight=1000)
        data = self.client.get(f"/api/outsourcing/workspace/?order={order.pk}").data
        batch = data["batches"][0]
        self.assertIsNone(batch["yield_rate"])
        self.assertEqual(batch["completion_rate"], 0)
        self.assertEqual(batch["waiting_weight"], "1000.000")
        self.assertEqual([task["ready_weight"] for task in data["operation_tasks"]], ["1000.000", "0.000"])
        self.assertTrue(all(task["yield_rate"] is None for task in data["operation_tasks"]))

    def test_repeated_forging_is_two_independent_photo_records(self):
        self.use_legacy_repeated_route()
        old_count = OutsourcingRecord.objects.count()
        for sequence in [1, 2]:
            capture = self.capture()
            body = self.record_body(capture)
            response = self.client.post("/api/outsourcing/records/", body, format="json")
            self.assertEqual(response.status_code, 201, response.data)
            self.assertEqual(response.data["sequence"], sequence)
            self.assertEqual(response.data["process"], "forging")
            self.assertEqual(Decimal(response.data["input_weight"]), self.ingot.current_weight)
            self.ingot.refresh_from_db()
        self.assertEqual(OutsourcingRecord.objects.count(), old_count + 2)
        self.assertEqual(self.ingot.completed_steps, 2)
        self.assertEqual(self.ingot.code, "VAR-01-20261017-11")
        self.assertEqual(OutsourcingIngot.objects.count(), 20)
        first, second = self.ingot.records.all()
        self.assertNotEqual(first.capture_id, second.capture_id)
        self.assertEqual(first.output_weight, second.input_weight)
        photo = self.client.get(f"/api/outsourcing/captures/{first.capture_id}/photos/plate/")
        self.assertEqual(photo.status_code, 302)
        self.assertTrue(photo["Location"].startswith("https://cos.test/"))
        with first.capture.plate_photo.open("rb") as original:
            self.assertEqual(original.read(8), b"\x89PNG\r\n\x1a\n")
        photo.close()

    def test_retry_is_idempotent_but_new_request_cannot_reuse_capture(self):
        body = self.record_body(self.capture())
        first = self.client.post("/api/outsourcing/records/", body, format="json")
        second = self.client.post("/api/outsourcing/records/", body, format="json")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.data["id"], second.data["id"])
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 1)
        body.update(request_id=str(uuid.uuid4()), version=self.ingot.version)
        self.assertEqual(self.client.post("/api/outsourcing/records/", body, format="json").status_code, 400)

    def test_invalid_weight_identity_and_process_do_not_mutate_ingot(self):
        body = self.record_body(self.capture())
        cases = [{"output_weight": value} for value in ["0", "-1", "NaN", "Infinity", "1.2345", "99999999"]]
        cases += [{"plate_code": "VAR-01-20261017-12"}, {"order_code": "WRONG"}, {"process": "finishing"}, {"operator": ""}, {"version": 0}]
        for patch in cases:
            response = self.client.post("/api/outsourcing/records/", {**body, **patch}, format="json")
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn("detail", response.data)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 0)
        self.assertEqual(self.ingot.current_weight, self.ingot.initial_weight)

    def test_capture_cannot_be_attributed_to_another_ingot(self):
        capture = self.capture()
        other = OutsourcingIngot.objects.select_related("order").get(code="VAR-01-20261017-12")
        body = self.record_body(capture, other)
        response = self.client.post("/api/outsourcing/records/", body, format="json")
        self.assertEqual(response.status_code, 400)
        self.capture(ingot=other, photos_from=self.ingot, expected=400)

    def test_manual_capture_does_not_claim_recognition(self):
        capture = self.capture(mode="manual")
        self.assertEqual(capture["recognized"], {})
        self.assertEqual(capture["mode"], "manual")
        response = self.client.post("/api/outsourcing/records/", self.record_body(capture), format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["source"], "manual")

    def test_requires_three_valid_images_and_rejects_non_images(self):
        response = self.client.post("/api/outsourcing/captures/", {"ingot_id": str(self.ingot.pk), "mode": "manual"}, format="multipart")
        self.assertEqual(response.status_code, 400)
        response = self.client.post("/api/outsourcing/captures/", {"ingot_id": str(self.ingot.pk), "mode": "manual", "plate_photo": SimpleUploadedFile("fake.png", b"not an image")}, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(OutsourcingCapture.objects.count(), 0)

    def test_finished_ingot_cannot_report_again(self):
        ingot = OutsourcingIngot.objects.get(code="VAR-01-20261017-01")
        response = self.client.post("/api/outsourcing/captures/", {"ingot_id": str(ingot.pk), "mode": "manual"}, format="multipart")
        self.assertEqual(response.status_code, 400)

    def test_assignment_updates_the_whole_started_batch_process(self):
        factory = "远航金属加工厂（模拟）"
        response = self.client.post("/api/outsourcing/assignments/", {"ingots": [{"id": str(self.ingot.pk), "version": self.ingot.version}], "factory": str(factory), "operator": "分派员"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.factory, factory)
        self.assertEqual(OutsourcingProcessFactory.objects.get(order=self.ingot.order, sequence=self.ingot.completed_steps + 1).factory, factory)

    def test_bulk_assignment_rolls_back_if_one_ingot_is_finished(self):
        finished = OutsourcingIngot.objects.get(code="VAR-01-20261017-01")
        factory = "远航金属加工厂（模拟）"
        previous_factory = self.ingot.factory
        response = self.client.post("/api/outsourcing/assignments/", {"ingots": [{"id": str(self.ingot.pk), "version": self.ingot.version}, {"id": str(finished.pk), "version": finished.version}], "factory": str(factory), "operator": "分派员"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.factory, previous_factory)
        self.assertEqual(self.ingot.assignments, [])

    def test_factory_must_match_the_current_order_process(self):
        body = self.record_body(self.capture())
        body["factory"] = "其他加工厂"
        response = self.client.post("/api/outsourcing/records/", body, format="json")
        self.assertEqual(response.status_code, 400)

    def test_no_completed_samples_has_no_artificial_weight_loss(self):
        order = OutsourcingOrder.objects.create(code="TEST-NEW", customer="测试客户", product="测试小锭", material="316L", steps=["forging", "forging"], due_date=self.ingot.order.due_date)
        OutsourcingIngot.objects.create(code="TEST-INGOT", order=order, furnace="VAR-TEST", produced_date=self.ingot.produced_date, factory=self.ingot.factory, initial_weight=1000, current_weight=1000)
        data = self.client.get(f"/api/outsourcing/workspace/?order={order.pk}").data
        self.assertEqual(data["summary"]["completed"], 0)
        self.assertEqual(Decimal(data["summary"]["loss"]), 0)
        self.assertEqual(Decimal(data["summary"]["in_process_weight"]), 1000)
        self.assertTrue(all(row["value"] == 0 for row in data["mass_funnel"]))

    def test_invalid_request_shape_has_chinese_detail(self):
        for path in ["demo", "records", "assignments"]:
            response = self.client.post(f"/api/outsourcing/{path}/", [], format="json")
            self.assertEqual(response.status_code, 400)
            self.assertIn("detail", response.data)

    def watermark_capture(self, sequence, operation_id=None):
        blob = self.watermark_blobs.setdefault(sequence, demo_photo(self.ingot, sequence, "watermark"))
        response = self.client.post("/api/outsourcing/captures/", {
            "ingot_id": str(self.ingot.pk), "mode": "demo", "sequence": sequence,
            **({"production_order_id": str(self.ingot.order.production_order_id), "operation_id": str(operation_id)} if operation_id else {}),
            "photo": SimpleUploadedFile(f"watermark-{sequence}.png", blob, content_type="image/png"),
        }, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(list(response.data["photos"]), ["watermark"])
        return response.data

    def batch_body(self, captures):
        return {"request_id": str(uuid.uuid4()), "ingot_id": str(self.ingot.pk), "version": self.ingot.version,
            "factory": str(self.ingot.factory), "operator": "集中补传经办人",
            "items": [{"capture_id": capture["id"], **capture["recognized"]} for capture in captures]}

    def test_watermark_batch_uses_processing_time_not_selection_or_upload_order(self):
        second = self.watermark_capture(2)
        first = self.watermark_capture(1)
        response = self.client.post("/api/outsourcing/records/batch/", self.batch_body([second, first]), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        records = list(self.ingot.records.all())
        self.assertEqual([record.capture_id for record in records], [uuid.UUID(first["id"]), uuid.UUID(second["id"])])
        self.assertLess(records[0].performed_at, records[1].performed_at)
        self.assertGreater(records[0].created_at, records[0].performed_at)
        self.assertEqual(records[0].output_weight, records[1].input_weight)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 2)
        self.assertEqual(self.ingot.current_weight, Decimal(second["recognized"]["output_weight"]))

    def test_late_earlier_photo_reorders_and_recalculates_existing_record(self):
        self.use_legacy_repeated_route()
        first = self.watermark_capture(1)
        second = self.watermark_capture(2)
        response = self.client.post("/api/outsourcing/records/batch/", self.batch_body([second]), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        later_record_id = response.data["records"][0]["id"]
        self.ingot.refresh_from_db()
        first_rechecked = self.watermark_capture(1)
        self.assertEqual(first["id"], first_rechecked["id"])
        response = self.client.post("/api/outsourcing/records/batch/", self.batch_body([first_rechecked]), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        later = OutsourcingRecord.objects.get(pk=later_record_id)
        self.assertEqual(later.sequence, 2)
        self.assertEqual(later.input_weight, Decimal(first["recognized"]["output_weight"]))
        self.assertEqual(later.output_weight, Decimal(second["recognized"]["output_weight"]))
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 2)

    def test_watermark_batch_rolls_back_when_any_photo_weight_is_invalid(self):
        captures = [self.watermark_capture(1), self.watermark_capture(2)]
        body = self.batch_body(captures)
        body["items"][1]["output_weight"] = "9999999"
        response = self.client.post("/api/outsourcing/records/batch/", body, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.ingot.records.exists())
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.current_weight, self.ingot.initial_weight)

    def test_watermark_batch_rejects_ambiguous_or_invalid_timestamps(self):
        captures = [self.watermark_capture(1), self.watermark_capture(2)]
        for value in ["", "invalid", "2026-10-16T08:00:00+08:00", "2099-01-01T00:00:00+08:00", captures[0]["recognized"]["watermark_at"]]:
            body = self.batch_body(captures)
            body["items"][1]["watermark_at"] = value
            response = self.client.post("/api/outsourcing/records/batch/", body, format="json")
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn("detail", response.data)
        self.assertFalse(self.ingot.records.exists())

    def test_watermark_batch_retry_and_duplicate_capture_protection(self):
        capture = self.watermark_capture(1)
        body = self.batch_body([capture])
        first = self.client.post("/api/outsourcing/records/batch/", body, format="json")
        retry = self.client.post("/api/outsourcing/records/batch/", body, format="json")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.data["records"][0]["id"], retry.data["records"][0]["id"])
        self.assertEqual(self.ingot.records.count(), 1)
        self.ingot.refresh_from_db()
        duplicate = {**body, "request_id": str(uuid.uuid4()), "version": self.ingot.version}
        self.assertEqual(self.client.post("/api/outsourcing/records/batch/", duplicate, format="json").status_code, 400)

    def test_all_remaining_watermark_photos_finish_the_route(self):
        captures = [self.watermark_capture(sequence) for sequence in [4, 3, 2, 1]]
        response = self.client.post("/api/outsourcing/records/batch/", self.batch_body(captures), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 4)
        self.assertEqual([record.sequence for record in self.ingot.records.all()], [1, 2, 3, 4])
        data = self.client.get(f"/api/outsourcing/workspace/?order={self.ingot.order_id}").data
        self.assertEqual(data["summary"]["completed"], 4)
        self.assertEqual(data["ingots"][10]["status"], "completed")

    def production_body(self, **patch):
        return {"code": f"SC-TEST-{uuid.uuid4().hex[:8]}", "customer": "测试客户", "product": "测试锻坯", "material": "316",
                "batch": "TEST-BATCH", "quantity": "2000.000", "due_date": "2026-10-30", "processes": ["forging", "forging"], **patch}

    def test_production_orders_are_persistent_and_demo_does_not_attach_real_contracts(self):
        data = self.client.get("/api/outsourcing/workspace/").data
        self.assertEqual(len(data["production_orders"]), 2)
        self.assertEqual(ProductionOperation.objects.count(), 8)
        self.assertTrue(all(order["production_order_id"] for order in data["orders"]))
        self.assertEqual(Contract.objects.count(), 0)
        record = OutsourcingRecord.objects.select_related("operation").first()
        self.assertEqual(record.operation.sequence, record.sequence)
        self.assertEqual(record.operation.process, record.process)
        self.client.post("/api/outsourcing/demo/", {}, format="json")
        self.assertEqual(ProductionOrder.objects.count(), 2)

    def test_register_production_order_with_existing_contract(self):
        contract = Contract.objects.create(code="HT-TEST", name="测试生产合同", status="active")
        response = self.client.post("/api/outsourcing/production-orders/", self.production_body(source_contract_id=str(contract.pk)), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["source_contract_code"], contract.code)
        operations = response.data["operations"]
        self.assertEqual([operation["sequence"] for operation in operations], [1, 2])
        self.assertNotEqual(operations[0]["id"], operations[1]["id"])
        self.assertEqual(operations[0]["label"], "第 1 道 · 锻造")
        self.assertEqual(operations[1]["label"], "第 2 道 · 锻造")
        self.assertTrue(ProductionOrder.objects.filter(pk=response.data["id"], source_contract=contract).exists())

    def test_production_order_rejects_invalid_source_quantity_and_route(self):
        contract = Contract.objects.create(code="HT-VOID", name="已作废合同", status="void")
        for patch in [{"source_contract_id": str(contract.pk)}, {"source_contract_id": str(uuid.uuid4())}, {"quantity": "NaN"}, {"processes": []}, {"processes": ["unknown"]}]:
            response = self.client.post("/api/outsourcing/production-orders/", self.production_body(**patch), format="json")
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn("detail", response.data)
        self.assertEqual(ProductionOrder.objects.count(), 2)

    def test_link_unassociated_outsourcing_order_to_matching_production_order(self):
        production = self.client.post("/api/outsourcing/production-orders/", self.production_body(), format="json").data
        order = OutsourcingOrder.objects.create(code="WX-REAL-TEST", customer="测试客户", product="测试锻坯", material="316", steps=["forging", "forging"], due_date=self.ingot.order.due_date)
        OutsourcingIngot.objects.create(code="REAL-TEST-1", order=order, furnace="VAR-TEST", produced_date=self.ingot.produced_date, factory=self.ingot.factory, initial_weight=1000, current_weight=1000)
        response = self.client.post(f"/api/outsourcing/orders/{order.pk}/production-order/", {"production_order_id": production["id"]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        order.refresh_from_db()
        self.assertEqual(str(order.production_order_id), production["id"])
        data = self.client.get(f"/api/outsourcing/workspace/?order={order.pk}").data["ingots"][0]
        self.assertEqual(data["production_order_code"], production["code"])
        self.assertEqual(len(data["operations"]), 2)

    def test_link_updates_existing_history_and_rejects_incompatible_route(self):
        production = self.client.post("/api/outsourcing/production-orders/", self.production_body(product=self.ingot.order.product, processes=self.ingot.order.steps, quantity="20000"), format="json").data
        old_operation = self.ingot.order.production_order.operations.get(sequence=1)
        capture = OutsourcingCapture.objects.create(ingot=self.ingot, operation=old_operation, version=self.ingot.version,
            mode="manual", process=self.ingot.order.steps[0], process_pass=1, fingerprint=str(uuid.uuid4()))
        response = self.client.post(f"/api/outsourcing/orders/{self.ingot.order_id}/production-order/", {"production_order_id": production["id"]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        capture.refresh_from_db()
        self.assertEqual(str(capture.operation.production_order_id), production["id"])
        self.assertFalse(OutsourcingRecord.objects.filter(ingot__order_id=self.ingot.order_id).exclude(operation__production_order_id=production["id"]).exists())
        order = OutsourcingOrder.objects.create(code="WX-BAD-ROUTE", customer="测试客户", product=self.ingot.order.product, material="316", steps=["cold-drawing"], due_date=self.ingot.order.due_date)
        response = self.client.post(f"/api/outsourcing/orders/{order.pk}/production-order/", {"production_order_id": production["id"]}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("工序顺序", response.data["detail"])

    def test_photo_rejects_another_production_order_or_wrong_repeated_operation(self):
        own = list(self.ingot.order.production_order.operations.all())
        other = ProductionOperation.objects.exclude(production_order_id=self.ingot.order.production_order_id).first()
        for operation in [other, own[1]]:
            response = self.client.post("/api/outsourcing/captures/", {
                "ingot_id": str(self.ingot.pk), "mode": "demo", "sequence": 1,
                "production_order_id": str(self.ingot.order.production_order_id), "operation_id": str(operation.pk),
                "photo": SimpleUploadedFile("photo.png", demo_photo(self.ingot, 1, "watermark"), content_type="image/png"),
            }, format="multipart")
            self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(OutsourcingCapture.objects.count(), 0)

    def test_unrecognized_photo_retains_explicit_operation_without_advancing_progress(self):
        operation = self.ingot.order.production_order.operations.first()
        blob = demo_photo(self.ingot, 1, "watermark")
        def upload(operation_id):
            return self.client.post("/api/outsourcing/captures/", {"ingot_id": str(self.ingot.pk), "mode": "manual", "production_order_id": str(self.ingot.order.production_order_id), "operation_id": str(operation_id), "photo": SimpleUploadedFile("photo.png", blob, content_type="image/png")}, format="multipart")
        response = upload(operation.pk)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["recognized"], {})
        self.assertEqual(response.data["operation"]["id"], str(operation.pk))
        self.assertEqual(OutsourcingCapture.objects.get(pk=response.data["id"]).operation_id, operation.pk)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 0)
        self.assertEqual(upload(self.ingot.order.production_order.operations.get(sequence=2).pk).status_code, 400)
        ingot = next(item for item in self.client.get("/api/outsourcing/workspace/").data["ingots"] if item["id"] == str(self.ingot.pk))
        self.assertEqual(len(ingot["pending_photos"]), 1)
        self.assertEqual(ingot["pending_photos"][0]["operation"]["id"], str(operation.pk))
        self.assertEqual(ingot["records"], [])

    def test_explicit_operations_survive_reverse_photo_upload_and_prevent_skipping(self):
        operations = list(self.ingot.order.production_order.operations.all())
        second = self.watermark_capture(2, operations[1].pk)
        skipped = self.client.post("/api/outsourcing/records/batch/", self.batch_body([second]), format="json")
        self.assertEqual(skipped.status_code, 400)
        self.assertFalse(self.ingot.records.exists())
        first = self.watermark_capture(1, operations[0].pk)
        pending = next(item for item in self.client.get("/api/outsourcing/workspace/").data["ingots"] if item["id"] == str(self.ingot.pk))["pending_photos"]
        self.assertEqual([photo["operation"]["sequence"] for photo in pending], [1, 2])
        response = self.client.post("/api/outsourcing/records/batch/", self.batch_body([second, first]), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(list(self.ingot.records.values_list("operation_id", flat=True)), [operations[0].pk, operations[1].pk])
        self.assertEqual([record["operation"]["id"] for record in response.data["records"]], [str(operations[0].pk), str(operations[1].pk)])
