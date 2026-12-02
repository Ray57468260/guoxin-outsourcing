import uuid
import shutil
import tempfile
from django.test import override_settings
from django.core.cache import cache
from apps.accounts.testing import AdminAPITestCase
from apps.accounts.models import UserAccess
from django.contrib.auth import get_user_model

from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from ..outsourcing import seed_demo, demo_photo
from ..models import OutsourcingIngot
from ..models import ProcessingLot, MaterialPhotoSubmission, MaterialPiece


class ProcessingLotTests(AdminAPITestCase):
    @classmethod
    def setUpTestData(cls):
        seed_demo()

    def setUp(self):
        cache.clear()
        folder = tempfile.mkdtemp(prefix="processing-lots-")
        self.addCleanup(shutil.rmtree, folder)
        override = override_settings(MEDIA_ROOT=folder)
        override.enable()
        self.addCleanup(override.disable)
        self.ingot = OutsourcingIngot.objects.get(code="VAR-01-20261017-11")
        self.photo = demo_photo(self.ingot, 1, "watermark")
        self.token = self.ingot.photo_code
        self.public = APIClient()
        self.choice = self.summary().data["choices"][0]

    def summary(self):
        return self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=self.token)

    def submit(self, submission_id=None, blob=None, choice=None, token=None, **extra):
        choice = choice or self.choice
        return self.public.post("/api/outsourcing/public-photo-upload/", {
            "submission_id": str(submission_id or uuid.uuid4()), "process": choice["process"],
            "process_pass": choice["process_pass"], "ticket": choice["ticket"],
            "photos": SimpleUploadedFile("photo.png", blob or self.photo, "image/png"), **extra,
        }, format="multipart", HTTP_X_UPLOAD_TOKEN=token or self.token)

    def upload_group(self, quantities, group_id=None):
        group_id = group_id or uuid.uuid4()
        ids = []
        choice = self.summary().data["choices"][0]
        for index, quantity in enumerate(quantities, 1):
            request_id = uuid.uuid4()
            response = self.submit(request_id, blob=self.photo + str(group_id).encode() + str(index).encode(), choice=choice,
                upload_group=str(group_id), photo_index=str(index), photo_count=str(len(quantities)))
            self.assertEqual(response.status_code, 201, response.data)
            item = MaterialPhotoSubmission.objects.get(submission_id=request_id)
            item.capture.recognized = {"fields": {"quantity": str(quantity), "quantity_unit": "根", "hold_temperature_c": "1160"},
                "sources": {"quantity": f"原图记录数量{quantity}根"}, "quality": {"acceptable": True, "issues": []}}
            item.capture.save(update_fields=["recognized"])
            ids.append(item.pk)
        return ids

    def approve(self, pk, quantity=None, target=34, weight="", temperature="1160"):
        url = f"/api/outsourcing/photo-reviews/{pk}/"
        detail = self.client.get(url).data
        values = {field["key"]: field["value"] for field in detail["fields"]}
        if quantity is not None:
            values["quantity"] = str(quantity)
        values.update(quantity_unit="根", hold_temperature_c=temperature)
        data = {"action": "confirm", "confirm": True, "revision": detail["revision"], "values": values,
            "target_quantity": target, "output_weight": weight, "performed_at": "2026-10-20"}
        return self.client.post(url, data, format="json"), data

    def test_twenty_plus_fourteen_keeps_two_records_and_distinct_parameters(self):
        first = self.upload_group([20, 20])
        second = self.upload_group([14])
        response, payload = self.approve(first[0], weight="100", temperature="1160")
        self.assertEqual(response.status_code, 200, response.data)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 0)
        self.assertEqual(ProcessingLot.objects.get().quantity, 20)
        self.assertFalse(self.ingot.records.exists())
        # 同一请求重试不重复累加；剩余上报仍可审核。
        retry = self.client.post(f"/api/outsourcing/photo-reviews/{first[0]}/", payload, format="json")
        self.assertEqual(retry.status_code, 200)
        workspace = self.client.get("/api/outsourcing/workspace/")
        row = next(row for row in workspace.data["ingots"] if row["id"] == str(self.ingot.pk))
        self.assertEqual(row["process_route"][0]["review_id"], second[0])
        self.assertEqual(row["process_route"][0]["batch_progress"]["completed_quantity"], 20)
        self.assertEqual(row["status"], "processing")
        self.assertEqual(row["processing_dates"], ["2026-10-20"])
        task = next(row for row in workspace.data["operation_tasks"] if row["order_id"] == str(self.ingot.order_id) and row["sequence"] == 1)
        self.assertEqual(task["completed_quantity"], 20)
        self.assertEqual(task["status"], "processing")
        response, _ = self.approve(second[0], weight="70", temperature="1140")
        self.assertEqual(response.status_code, 200, response.data)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 1)
        self.assertEqual(self.ingot.current_weight, 170)
        self.assertEqual(self.ingot.records.get().capture.archived_data["quantity"], "34")
        report = self.client.get(f"/api/outsourcing/ingots/{self.ingot.pk}/forging-report/?process_pass=1")
        self.assertEqual(report.status_code, 200)
        self.assertEqual([row["quantity"] for row in report.data["batches"]], [20, 14])
        self.assertEqual(report.data["values"]["hold_temperature_c"], "")
        self.assertEqual(report.data["values"]["quantity"], "34")
        self.assertNotIn("warnings", report.data)
        html = self.client.get(f"/api/outsourcing/ingots/{self.ingot.pk}/forging-report/?process_pass=1&download=html")
        self.assertContains(html, "1160")
        self.assertContains(html, "1140")
        self.assertContains(html, "已完成 34 / 34")

    def test_piece_codes_are_unique_stable_and_share_the_batch_upload_scope(self):
        url = f"/api/outsourcing/ingots/{self.ingot.pk}/piece-codes/"
        response = self.client.post(url, {"quantity": 34}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        codes = response.data["pieces"]
        self.assertEqual(len(codes), 34)
        self.assertEqual(len({item["token"] for item in codes}), 34)
        repeated = self.client.post(url, {"quantity": 34}, format="json")
        self.assertEqual([item["token"] for item in repeated.data["pieces"]], [item["token"] for item in codes])
        self.assertEqual(self.client.post(url, {"quantity": 35}, format="json").status_code, 400)
        self.assertEqual(self.public.get(url).status_code, 401)
        piece = MaterialPiece.objects.get(ingot=self.ingot, number=7)
        summary = self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=piece.photo_code)
        self.assertEqual(summary.data["piece_code"], piece.code)
        self.assertEqual(summary.data["material_code"], self.ingot.code)
        response = self.submit(token=piece.photo_code, choice=summary.data["choices"][0],
            upload_group=str(uuid.uuid4()), photo_index="1", photo_count="1")
        self.assertEqual(response.status_code, 201, response.data)
        submission = MaterialPhotoSubmission.objects.get()
        self.assertEqual(submission.ingot, self.ingot)
        self.assertEqual(submission.capture.context["scanned_piece_code"], piece.code)
        self.assertFalse(ProcessingLot.objects.exists())
        self.ingot.photo_upload_enabled = False
        self.ingot.save(update_fields=["photo_upload_enabled"])
        self.assertEqual(self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=piece.photo_code).status_code, 403)

    def test_piece_codes_require_business_role_module_and_csrf(self):
        url = f"/api/outsourcing/ingots/{self.ingot.pk}/piece-codes/"
        user = get_user_model().objects.create_user(username="piece-code-operator")
        access = UserAccess.objects.create(user=user, role="operator", modules=["oa"])
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user)
        self.assertEqual(client.get(url).status_code, 403)
        access.modules = ["outsourcing"]
        access.save()
        self.assertEqual(client.get(url).status_code, 200)
        self.assertEqual(client.post(url, {"quantity": 34}, format="json").status_code, 403)
        access.role = "viewer"
        access.save()
        self.assertEqual(client.get(url).status_code, 403)
        self.assertFalse(MaterialPiece.objects.exists())

    def test_conflicting_or_unsourced_count_is_blank_and_needs_manual_check(self):
        ids = self.upload_group([20, 14])
        detail = self.client.get(f"/api/outsourcing/photo-reviews/{ids[0]}/").data
        self.assertEqual(next(field["value"] for field in detail["fields"] if field["key"] == "quantity"), "")
        response, _ = self.approve(ids[0])
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ProcessingLot.objects.exists())
        response, _ = self.approve(ids[0], quantity=20)
        self.assertEqual(response.status_code, 200, response.data)

    def test_overrun_and_missing_count_fail_without_progress_changes(self):
        ids = self.upload_group([35])
        response, _ = self.approve(ids[0])
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ProcessingLot.objects.exists())
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 0)

    def test_unsourced_quantity_is_not_copied_from_ai_or_plan(self):
        ids = self.upload_group([34])
        item = MaterialPhotoSubmission.objects.get(pk=ids[0])
        item.capture.recognized["sources"] = {}
        item.capture.save(update_fields=["recognized"])
        result = self.client.get(f"/api/outsourcing/photo-reviews/{ids[0]}/")
        self.assertEqual(next(field["value"] for field in result.data["fields"] if field["key"] == "quantity"), "")

    def test_stale_review_cannot_ignore_another_batch_confirmation(self):
        first, second = self.upload_group([20]), self.upload_group([14])
        url = f"/api/outsourcing/photo-reviews/{second[0]}/"
        old = self.client.get(url).data
        self.assertEqual(self.approve(first[0])[0].status_code, 200)
        result = self.client.post(url, {"action": "confirm", "confirm": True, "revision": old["revision"],
            "values": {field["key"]: field["value"] for field in old["fields"]}}, format="json")
        self.assertEqual(result.status_code, 400)
        self.assertEqual(ProcessingLot.objects.count(), 1)

    def test_incomplete_photo_group_cannot_confirm_or_recognize(self):
        response = self.submit(upload_group=str(uuid.uuid4()), photo_index="1", photo_count="2")
        self.assertEqual(response.status_code, 201)
        item = MaterialPhotoSubmission.objects.get()
        url = f"/api/outsourcing/photo-reviews/{item.pk}/"
        detail = self.client.get(url).data
        self.assertFalse(detail["can_confirm"])
        self.assertIn("未传齐", detail["confirm_block_reason"])
        self.assertEqual(self.client.post(url, {"action": "recognize"}, format="json").status_code, 400)

    def test_unknown_weight_remains_unknown_in_workspace(self):
        ids = self.upload_group([34])
        response, _ = self.approve(ids[0])
        self.assertEqual(response.status_code, 200, response.data)
        self.ingot.refresh_from_db()
        self.assertIsNone(self.ingot.current_weight)
        self.assertEqual(self.client.get("/api/outsourcing/workspace/").status_code, 200)

    def test_cross_material_group_rejected_and_anonymous_cannot_confirm(self):
        ids = self.upload_group([20])
        item = MaterialPhotoSubmission.objects.get(pk=ids[0])
        from ..models import OutsourcingIngot
        other = OutsourcingIngot.objects.exclude(pk=self.ingot.pk).first()
        response = self.submit(token=other.photo_code, upload_group=str(item.upload_group), photo_index="1", photo_count="1")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(APIClient().post(f"/api/outsourcing/photo-reviews/{item.pk}/", {"action": "confirm"}).status_code, 401)

    def test_repeated_photos_in_another_group_cannot_double_count(self):
        first = self.upload_group([20])
        self.assertEqual(self.approve(first[0])[0].status_code, 200)
        second = self.upload_group([14])
        original = MaterialPhotoSubmission.objects.get(pk=first[0])
        MaterialPhotoSubmission.objects.filter(pk=second[0]).update(sha256=original.sha256)
        response, _ = self.approve(second[0])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(ProcessingLot.objects.count(), 1)
