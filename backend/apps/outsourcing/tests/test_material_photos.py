import base64
import json
import fitz
import shutil
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import UserAccess
from apps.accounts.testing import AdminAPITestCase
from ..models import OutsourcingCapture, OutsourcingIngot, OutsourcingRecord, MaterialPhotoSubmission
from ..outsourcing import demo_photo, seed_demo
from ..photos.views import MaterialPhotoThrottle
from common.deepseek_client import DeepSeekError


class MaterialPhotoTests(AdminAPITestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = tempfile.mkdtemp(prefix="material-photo-tests-")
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
        cache.clear()
        ai_patch = patch("apps.outsourcing.processing.recognition.DeepSeekClient")
        self.ai = ai_patch.start().return_value
        self.addCleanup(ai_patch.stop)
        self.ai.config.model = "deepseek-flash"
        self.ai.chat.return_value = {"model": "deepseek-flash", "content": json.dumps({
            "quality": {"acceptable": True, "issues": []},
            "fields": {"weight_reading": "100", "weight_unit": "kg", "weight_basis": "net"},
            "sources": {"weight_reading": "照片1称重显示100", "weight_unit": "照片1单位kg"},
        })}
        self.ingot = OutsourcingIngot.objects.get(code="VAR-01-20261017-11")
        self.photo = demo_photo(self.ingot, 1, "watermark")
        self.public = APIClient(enforce_csrf_checks=True)
        self.code_url = f"/api/outsourcing/ingots/{self.ingot.pk}/photo-code/"
        self.token = self.ingot.photo_code
        self.choice = self.summary().data["choices"][0]

    def summary(self, token=None):
        return self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=token or self.token)

    def submit(self, submission_id=None, blob=None, token=None, choice=None, **extra):
        choice = choice or self.choice
        return self.public.post("/api/outsourcing/public-photo-upload/", {
            "submission_id": str(submission_id or uuid.uuid4()), "process": choice["process"],
            "process_pass": choice["process_pass"], "ticket": choice["ticket"],
            "photos": SimpleUploadedFile("photo.png", self.photo if blob is None else blob, "image/png"), **extra,
        }, format="multipart", HTTP_X_UPLOAD_TOKEN=token or self.token)

    def test_code_exists_at_creation_and_is_identical_on_reprint(self):
        codes = list(OutsourcingIngot.objects.values_list("photo_code", flat=True))
        self.assertEqual(len(codes), len(set(codes)))
        self.assertTrue(all(len(code) == 43 for code in codes))
        first = self.client.get(self.code_url)
        second = self.client.get(self.code_url)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data["entry_url"], second.data["entry_url"])
        self.assertEqual(first.data["qr_svg"], second.data["qr_svg"])
        self.assertEqual(first.data["qr_png"], second.data["qr_png"])
        png = base64.b64decode(first.data["qr_png"].split(",", 1)[1])
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(fitz.Pixmap(png).width, 240)
        self.assertEqual(first.data["token"], self.token)
        self.assertFalse(first.data["wechat_ready"])
        self.assertNotIn("process", first.data)
        workspace = self.client.get("/api/outsourcing/workspace/")
        self.assertNotIn("photo_code", workspace.data["ingots"][0])

    def test_public_summary_is_minimal_and_lists_only_material_route(self):
        result = self.summary()
        self.assertEqual(result.status_code, 200)
        self.assertIn("no-store", result["Cache-Control"])
        self.assertEqual(set(result.data), {"material_code", "choices", "daily_limit", "completed"})
        self.assertEqual([choice["process"] for choice in result.data["choices"]], self.ingot.order.steps[:1])
        for choice in result.data["choices"]:
            self.assertNotIn("factory_id", choice)
            self.assertNotIn("requirements", choice)
            self.assertNotIn("photos", choice)

    def test_upload_saves_pending_without_ai_and_retry_returns_receipt(self):
        request_id = uuid.uuid4()
        first = self.submit(request_id)
        self.assertEqual(first.status_code, 201, first.data)
        self.assertNotIn("photos", first.data)
        self.assertEqual(first.data, self.submit(request_id).data)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.photo_upload_count, 1)
        self.assertEqual(self.ingot.completed_steps, 0)
        submission = MaterialPhotoSubmission.objects.get(ingot=self.ingot)
        self.assertEqual(submission.capture.context["factory"], str(self.ingot.factory))
        self.assertEqual(submission.capture.recognition_status, "pending")
        self.assertEqual(submission.capture.archived_data, {})
        self.assertIsNone(submission.capture.archived_at)
        self.ai.chat.assert_not_called()
        url = f"/api/outsourcing/captures/{submission.capture_id}/photos/watermark/"
        self.assertEqual(self.public.get(url).status_code, 401)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("https://cos.test/"))
        response.close()
        self.assertEqual(self.submit(request_id, self.photo + b"changed").status_code, 400)
        self.assertEqual(self.submit(request_id, choice={**self.choice, "process_pass": 2}).status_code, 400)

    def test_ai_unavailable_does_not_block_upload(self):
        self.ai.chat.side_effect = DeepSeekError("upstream unavailable")
        response = self.submit()
        self.assertEqual(response.status_code, 201, response.data)
        self.ai.chat.assert_not_called()
        self.assertEqual(MaterialPhotoSubmission.objects.count(), 1)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.photo_upload_count, 1)

    def test_legacy_validation_only_checks_image_without_ai(self):
        before_files = {path for path in Path(self.media).rglob("*") if path.is_file()}
        before_count = OutsourcingCapture.objects.count()
        request_id = uuid.uuid4()
        response = self.submit(request_id, validate_only="true")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["validated"])
        self.assertFalse(MaterialPhotoSubmission.objects.exists())
        self.assertEqual(OutsourcingCapture.objects.count(), before_count)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.photo_upload_count, 0)
        self.assertEqual({path for path in Path(self.media).rglob("*") if path.is_file()}, before_files)
        self.assertEqual(self.submit(request_id).status_code, 201)
        self.ai.chat.assert_not_called()
        self.assertEqual(self.submit(request_id).status_code, 201)
        self.ai.chat.assert_not_called()
        self.assertEqual(self.submit(validate_only="false").status_code, 400)

    def test_old_validation_token_cannot_bypass_image_validation(self):
        self.assertEqual(self.submit(blob=b"invalid", validation_token="old-token").status_code, 400)
        self.assertFalse(MaterialPhotoSubmission.objects.exists())
        self.assertEqual(self.submit(validation_token="old-token").status_code, 201)
        self.ai.chat.assert_not_called()

    def test_progress_and_factory_change_keep_code_but_refresh_selection(self):
        OutsourcingIngot.objects.filter(pk=self.ingot.pk).update(completed_steps=1, version=2)
        self.assertEqual(self.summary().status_code, 200)
        # 模拟尚无报工证据的批次改派，避免绕过既有“有照片/报工后不可改派”规则。
        OutsourcingRecord.objects.filter(ingot__order=self.ingot.order).delete()
        OutsourcingIngot.objects.filter(order=self.ingot.order).update(completed_steps=0)
        assignment = self.ingot.order.process_factories.get(sequence=1)
        other_factory = "变更后的加工厂"
        assignment.factory = other_factory
        assignment.save()
        self.assertEqual(self.summary().status_code, 200)
        self.assertEqual(self.submit().status_code, 400)
        current = self.summary().data["choices"][0]
        self.assertEqual(current["factory"], other_factory)
        response = self.submit(choice=current)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.client.get(self.code_url).data["token"], self.token)

    def review_url(self):
        item = MaterialPhotoSubmission.objects.filter(ingot=self.ingot).first()
        return f"/api/outsourcing/photo-reviews/{item.pk}/"

    def recognized_review(self):
        self.assertEqual(self.submit().status_code, 201)
        response = self.client.post(self.review_url(), {"action": "recognize"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def confirmation(self, snapshot):
        return {"action": "confirm", "confirm": True, "revision": snapshot["revision"],
                "values": {field["key"]: field["value"] for field in snapshot["fields"]},
                "output_weight": "100", "performed_at": "2026-10-20"}

    def test_review_confirmation_advances_once_and_keeps_fixed_code(self):
        snapshot = self.recognized_review()
        capture = MaterialPhotoSubmission.objects.get(ingot=self.ingot).capture
        self.assertEqual(capture.recognition_status, "review_pending")
        self.assertIsNone(capture.archived_at)
        self.assertFalse(self.ingot.records.exists())
        self.assertTrue(snapshot["can_confirm"])
        self.assertTrue(snapshot["is_current_step"])
        self.assertEqual(snapshot["confirm_block_reason"], "")
        data = self.confirmation(snapshot)
        data["values"]["surface_quality"] = "人工核对表面正常"
        url = self.review_url()
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["confirmed"])
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 1)
        self.assertEqual(self.ingot.photo_code, self.token)
        self.assertEqual(self.ingot.records.get().capture.archived_data["surface_quality"], "人工核对表面正常")
        self.assertEqual(self.client.post(url, data, format="json").status_code, 200)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 1)
        self.assertEqual(self.ingot.records.count(), 1)
        next_choice = self.summary().data["choices"][0]
        self.assertEqual(next_choice["process"], self.ingot.order.steps[1])
        self.assertEqual(self.submit().status_code, 400)
        self.assertEqual(self.submit(choice=next_choice).status_code, 201)

    def test_unrecognized_and_new_photos_block_confirmation(self):
        self.assertEqual(self.submit().status_code, 201)
        url = self.review_url()
        snapshot = self.client.get(url).data
        self.assertFalse(snapshot["can_confirm"])
        self.assertTrue(snapshot["is_current_step"])
        self.assertIn("还有 1 张照片未完成 AI 识别", snapshot["confirm_block_reason"])
        self.assertEqual(self.client.post(url, self.confirmation(snapshot), format="json").status_code, 400)
        snapshot = self.client.post(url, {"action": "recognize"}, format="json").data
        self.assertEqual(self.submit().status_code, 201)
        self.assertEqual(self.client.post(url, self.confirmation(snapshot), format="json").status_code, 400)
        latest = self.client.post(url, {"action": "recognize"}, format="json")
        self.assertEqual(latest.status_code, 200, latest.data)
        self.assertEqual(len(latest.data["photos"]), 2)
        self.assertEqual(self.ai.chat.call_count, 2)
        self.assertEqual(self.client.post(url, self.confirmation(latest.data), format="json").status_code, 200)

    def test_review_explains_changed_progress_before_missing_recognition(self):
        self.assertEqual(self.submit().status_code, 201)
        url = self.review_url()
        for completed, message in [(1, "材料当前待报为第 2 道工序"),
                                   (len(self.ingot.order.steps), "已完成全部")]:
            with self.subTest(completed=completed):
                OutsourcingIngot.objects.filter(pk=self.ingot.pk).update(completed_steps=completed)
                snapshot = self.client.get(url).data
                self.assertFalse(snapshot["can_confirm"])
                self.assertFalse(snapshot["is_current_step"])
                self.assertIn(message, snapshot["confirm_block_reason"])
                self.assertNotIn("未完成 AI 识别", snapshot["confirm_block_reason"])
                response = self.client.post(url, self.confirmation(snapshot), format="json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.data["detail"], snapshot["confirm_block_reason"])
                self.ingot.refresh_from_db()
                self.assertEqual(self.ingot.completed_steps, completed)

    def test_recognized_historical_review_cannot_advance_again(self):
        self.recognized_review()
        OutsourcingIngot.objects.filter(pk=self.ingot.pk).update(completed_steps=len(self.ingot.order.steps))
        snapshot = self.client.get(self.review_url()).data
        self.assertTrue(all(photo["recognized"] for photo in snapshot["photos"]))
        self.assertFalse(snapshot["can_confirm"])
        self.assertIn("已完成全部", snapshot["confirm_block_reason"])
        self.assertEqual(self.client.post(self.review_url(), self.confirmation(snapshot), format="json").status_code, 400)

    def test_review_links_workbench_editor_and_reads_back_manual_correction(self):
        snapshot = self.recognized_review()
        self.assertEqual(snapshot["ingot_id"], str(self.ingot.pk))
        self.assertEqual(snapshot["sequence"], 1)
        self.assertEqual(self.client.post(self.review_url(), self.confirmation(snapshot), format="json").status_code, 200)
        url = f"/api/outsourcing/ingots/{self.ingot.pk}/processes/1/"
        state = self.client.get(url).data
        body = {"revision": state["revision"], "factory": state["factory"], "actual_completed": True,
            "performed_at": "2026-10-21", "input_weight": state["record"]["input_weight"],
            "output_weight": "90", "operator": "人工核对", "note": "历史更正", "values": state["values"]}
        body["values"]["surface_quality"] = "修改后的表面质量"
        self.assertEqual(self.client.post(url, {"payload": json.dumps(body)}, format="json").status_code, 200)
        refreshed = self.client.get(self.review_url()).data
        self.assertEqual(refreshed["output_weight"], "90.000")
        self.assertEqual(next(field["value"] for field in refreshed["fields"] if field["key"] == "surface_quality"), "修改后的表面质量")
        self.assertTrue(refreshed["actual_completed"])
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 1)

    def test_review_keeps_photos_on_ai_failure_and_allows_retry(self):
        self.assertEqual(self.submit().status_code, 201)
        url = self.review_url()
        self.ai.chat.side_effect = DeepSeekError("private-upstream-error")
        failed = self.client.post(url, {"action": "recognize"}, format="json")
        self.assertEqual(failed.status_code, 400)
        self.assertNotIn("private-upstream-error", str(failed.data))
        self.assertEqual(MaterialPhotoSubmission.objects.count(), 1)
        self.ai.chat.side_effect = None
        self.assertEqual(self.client.post(url, {"action": "recognize"}, format="json").status_code, 200)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 0)

    def test_review_requires_admin_and_csrf(self):
        self.assertEqual(self.submit().status_code, 201)
        url = self.review_url()
        self.assertEqual(self.public.get(url).status_code, 401)
        self.assertEqual(self.public.post(url, {"action": "recognize"}, format="json").status_code, 401)
        user = get_user_model().objects.create_user(username="photo-review-role")
        access = UserAccess.objects.create(user=user, role="operator", modules=["outsourcing"])
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user)
        for role in ["operator", "viewer"]:
            access.role = role
            access.save()
            self.assertEqual(client.get(url).status_code, 403)
            self.assertEqual(client.get("/api/outsourcing/photo-reviews/").status_code, 403)
        access.role = "admin"
        access.save()
        self.assertEqual(client.get(url).status_code, 200)
        self.assertEqual(client.post(url, {"action": "recognize"}, format="json").status_code, 403)
        client.get("/api/auth/session/")
        csrf = client.cookies["csrftoken"].value
        response = client.post(url, {"action": "recognize"}, format="json", HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 200, response.data)

    def test_confirmation_rejects_invalid_weight_date_and_missing_acknowledgement(self):
        snapshot = self.recognized_review()
        for override in [{"confirm": False}, {"output_weight": "999999"}, {"performed_at": "bad"}, {"values": {}}]:
            response = self.client.post(self.review_url(), {**self.confirmation(snapshot), **override}, format="json")
            self.assertEqual(response.status_code, 400, response.data)
            self.ingot.refresh_from_db()
            self.assertEqual(self.ingot.completed_steps, 0)
            self.assertFalse(self.ingot.records.exists())

    def test_completed_material_has_no_upload_choice_and_repeated_process_uses_pass(self):
        steps = self.ingot.order.steps
        self.ingot.order.steps = [steps[0], steps[0]]
        self.ingot.order.production_order = None
        self.ingot.order.save()
        self.ingot.completed_steps = 1
        self.ingot.save()
        result = self.summary()
        self.assertEqual(result.data["choices"][0]["process_pass"], 2)
        self.assertEqual(self.submit().status_code, 400)
        self.ingot.completed_steps = 2
        self.ingot.save()
        self.assertTrue(self.summary().data["completed"])
        self.assertEqual(self.summary().data["choices"], [])

    def test_queue_groups_photos_and_has_pagination(self):
        self.assertEqual(self.submit().status_code, 201)
        self.assertEqual(self.submit().status_code, 201)
        response = self.client.get("/api/outsourcing/photo-reviews/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(response.data["results"][0]["photo_count"], 2)
        self.assertFalse(response.data["has_more"])
        self.assertEqual(self.client.get("/api/outsourcing/photo-reviews/?page=0").status_code, 400)

    def test_full_route_upload_review_completion_and_finished_upload_lock(self):
        from ..models import OutsourcingProcessFactory
        order = self.ingot.order
        process = order.steps[0]
        order.steps = [process, process]
        order.production_order = None
        order.save()
        for sequence in [1, 2]:
            OutsourcingProcessFactory.objects.update_or_create(order=order, sequence=sequence, defaults={"factory": self.ingot.factory})

        def material():
            result = self.client.get("/api/outsourcing/workspace/")
            self.assertEqual(result.status_code, 200)
            return next(item for item in result.data["ingots"] if item["id"] == str(self.ingot.pk))

        before = material()
        self.assertEqual([step["status"] for step in before["process_route"]], ["待上报", "未开始"])
        self.assertEqual([step["process_pass"] for step in before["process_route"]], [1, 2])
        self.assertFalse(MaterialPhotoSubmission.objects.filter(ingot=self.ingot).exists())
        for sequence in [1, 2]:
            choice = self.summary().data["choices"][0]
            self.assertEqual(choice["process_pass"], sequence)
            request_id = uuid.uuid4()
            self.assertEqual(self.submit(request_id, choice=choice).status_code, 201)
            self.assertEqual(self.ai.chat.call_count, sequence - 1)
            current = material()["process_route"][sequence - 1]
            self.assertEqual(current["status"], "待审核")
            review_url = f"/api/outsourcing/photo-reviews/{current['review_id']}/"
            snapshot = self.client.post(review_url, {"action": "recognize"}, format="json").data
            self.assertEqual(material()["completed_steps"], sequence - 1)
            body = self.confirmation(snapshot)
            body["output_weight"] = str(110 - sequence * 10)
            result = self.client.post(review_url, body, format="json")
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(material()["completed_steps"], sequence)
            self.assertEqual(material()["process_route"][sequence - 1]["status"], "已完成")
            self.assertEqual(self.client.post(review_url, body, format="json").status_code, 200)
        final = material()
        self.assertEqual(final["steps"], [process, process])
        self.assertEqual([step["status"] for step in final["process_route"]], ["已完成", "已完成"])
        self.assertTrue(all(step["actual_completed"] and step["photo_count"] for step in final["process_route"]))
        self.assertEqual(self.summary().data["choices"], [])
        self.assertTrue(self.summary().data["completed"])
        captures = OutsourcingCapture.objects.filter(ingot=self.ingot).count()
        for request in [None, request_id]:
            result = self.submit(request, choice=choice)
            self.assertEqual(result.status_code, 400)
            self.assertIn("全部工序", result.data["detail"])
        self.assertEqual(OutsourcingCapture.objects.filter(ingot=self.ingot).count(), captures)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.photo_upload_count, 2)
        self.assertEqual(self.ai.chat.call_count, 2)

    def test_admin_rewind_invalidates_old_confirmation_and_can_review_again(self):
        snapshot = self.recognized_review()
        old_confirmation = self.confirmation(snapshot)
        self.assertEqual(self.client.post(self.review_url(), old_confirmation, format="json").status_code, 200)
        self.ingot.refresh_from_db()
        result = self.client.post(f"/api/outsourcing/ingots/{self.ingot.pk}/progress/", {
            "request_id": str(uuid.uuid4()), "confirm": True, "version": self.ingot.version,
            "completed_steps": 0, "reason": "回撤重测审核"}, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(self.client.post(self.review_url(), old_confirmation, format="json").status_code, 400)
        reopened = self.client.get(self.review_url()).data
        self.assertFalse(reopened["confirmed"])
        self.assertTrue(reopened["can_confirm"])
        self.assertEqual(self.client.post(self.review_url(), self.confirmation(reopened), format="json").status_code, 200)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.completed_steps, 1)
        self.assertEqual(self.ingot.records.count(), 1)
        self.assertEqual(MaterialPhotoSubmission.objects.filter(ingot=self.ingot).count(), 1)

    def test_review_recognizes_only_requested_photo_and_rejects_foreign_id(self):
        self.assertEqual(self.submit().status_code, 201)
        self.assertEqual(self.submit().status_code, 201)
        url = self.review_url()
        photo = MaterialPhotoSubmission.objects.filter(ingot=self.ingot).first()
        response = self.client.post(url, {"action": "recognize", "capture_id": str(photo.capture_id)}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["can_confirm"])
        self.assertEqual(sum(item["recognized"] for item in response.data["photos"]), 1)
        self.ai.chat.assert_called_once()
        response = self.client.post(url, {"action": "recognize", "capture_id": str(uuid.uuid4())}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post(url, {"action": "confirm", "confirm": True}, format="json").status_code, 400)

    def test_unassigned_factory_and_invalid_process_are_rejected(self):
        self.ingot.order.process_factories.filter(sequence=1).delete()
        choice = self.summary().data["choices"][0]
        self.assertFalse(choice["available"])
        self.assertEqual(choice["factory"], "")
        self.assertEqual(self.submit().status_code, 400)
        self.assertEqual(self.submit(process="unrelated-process").status_code, 400)
        self.assertEqual(self.submit(factory_id=str(self.ingot.factory)).status_code, 400)
        self.assertEqual(self.submit(factory="伪造的加工厂").status_code, 400)
        self.assertEqual(self.submit(ingot_id=str(self.ingot.pk)).status_code, 400)
        self.assertEqual(self.submit(token="x" * 43).status_code, 401)
        self.assertEqual(self.submit(token=str(self.ingot.pk)).status_code, 401)

    def test_selection_ticket_cannot_be_used_for_another_material(self):
        other = OutsourcingIngot.objects.exclude(pk=self.ingot.pk).first()
        self.assertEqual(self.submit(token=other.photo_code).status_code, 400)

    def test_daily_limit_recovers_next_day_and_retry_works_at_limit(self):
        request_id = uuid.uuid4()
        self.assertEqual(self.submit(request_id).status_code, 201)
        OutsourcingIngot.objects.filter(pk=self.ingot.pk).update(photo_upload_day=timezone.localdate(), photo_upload_count=80)
        self.assertEqual(self.submit().status_code, 403)
        self.assertEqual(self.submit(request_id).status_code, 201)
        OutsourcingIngot.objects.filter(pk=self.ingot.pk).update(photo_upload_day=timezone.localdate() - timedelta(days=1))
        self.assertEqual(self.submit().status_code, 201)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.photo_upload_count, 1)
        self.assertEqual(self.ingot.photo_code, self.token)

    def test_disable_and_resume_preserve_same_code(self):
        self.assertEqual(self.client.patch(self.code_url, {"enabled": False}, format="json").status_code, 200)
        self.assertEqual(self.summary().status_code, 403)
        self.assertEqual(self.submit().status_code, 403)
        self.assertEqual(self.client.patch(self.code_url, {"enabled": True}, format="json").data["token"], self.token)
        self.assertEqual(self.summary().status_code, 200)
        self.assertEqual(self.submit().status_code, 201)

    def test_original_apis_remain_protected(self):
        for url in ["/api/outsourcing/workspace/", self.code_url]:
            self.assertEqual(self.public.get(url, HTTP_X_UPLOAD_TOKEN=self.token).status_code, 401)
        for url in ["/api/outsourcing/mock-scan/", "/api/outsourcing/screenshots/", "/api/ai/approve/"]:
            self.assertEqual(self.public.post(url, {}, HTTP_X_UPLOAD_TOKEN=self.token).status_code, 401)

    def test_role_module_and_csrf_protect_code_management(self):
        user = get_user_model().objects.create_user(username="material-operator")
        access = UserAccess.objects.create(user=user, role="operator", modules=["oa"])
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user)
        self.assertEqual(client.get(self.code_url).status_code, 403)
        access.modules = ["outsourcing"]
        access.save()
        self.assertEqual(client.get(self.code_url).status_code, 200)
        self.assertEqual(client.patch(self.code_url, {"enabled": False}, format="json").status_code, 403)
        client.get("/api/auth/session/")
        csrf = client.cookies["csrftoken"].value
        self.assertEqual(client.patch(self.code_url, {"enabled": False}, format="json", HTTP_X_CSRFTOKEN=csrf).status_code, 200)
        access.role = "viewer"
        access.save()
        self.assertEqual(client.get(self.code_url).status_code, 403)

    def test_invalid_images_and_expired_selection_do_not_consume_quota(self):
        self.assertEqual(self.submit(blob=b"invalid-image").status_code, 400)
        self.assertEqual(self.submit(blob=b"x" * (10 * 1024 * 1024 + 1)).status_code, 400)
        self.assertEqual(self.submit(ticket="invalid").status_code, 400)
        with patch("django.core.signing.time.time", return_value=timezone.now().timestamp() + 901):
            self.assertEqual(self.submit().status_code, 400)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.photo_upload_count, 0)

    def test_receipt_failure_rolls_back_files_capture_and_quota(self):
        before_files = {path for path in Path(self.media).rglob("*") if path.is_file()}
        before_count = OutsourcingCapture.objects.count()
        with patch("apps.outsourcing.photos.materials.MaterialPhotoSubmission.objects.create", side_effect=IntegrityError):
            response = self.submit()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(OutsourcingCapture.objects.count(), before_count)
        self.ingot.refresh_from_db()
        self.assertEqual(self.ingot.photo_upload_count, 0)
        self.assertEqual({path for path in Path(self.media).rglob("*") if path.is_file()}, before_files)

    def test_forged_forwarding_header_does_not_bypass_throttle(self):
        cache.clear()
        with patch.object(MaterialPhotoThrottle, "rate", "2/min"):
            for address in ["10.0.0.1", "10.0.0.2"]:
                self.assertEqual(self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=self.token, HTTP_X_FORWARDED_FOR=address).status_code, 200)
            self.assertEqual(self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=self.token, HTTP_X_FORWARDED_FOR="10.0.0.3").status_code, 429)

    def test_loopback_nginx_real_ips_have_separate_limits(self):
        cache.clear()
        with patch.object(MaterialPhotoThrottle, "rate", "2/min"):
            for _ in range(2):
                response = self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=self.token,
                    REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="203.0.113.20")
                self.assertEqual(response.status_code, 200)
            limited = self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=self.token,
                REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="203.0.113.20")
            self.assertEqual(limited.status_code, 429)
            other = self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=self.token,
                REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="203.0.113.21")
            self.assertEqual(other.status_code, 200)

    def test_direct_clients_cannot_forge_real_ip_to_bypass_limit(self):
        cache.clear()
        with patch.object(MaterialPhotoThrottle, "rate", "2/min"):
            for address in ["203.0.113.20", "203.0.113.21"]:
                response = self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=self.token,
                    REMOTE_ADDR="192.0.2.10", HTTP_X_REAL_IP=address)
                self.assertEqual(response.status_code, 200)
            limited = self.public.get("/api/outsourcing/public-photo-upload/", HTTP_X_UPLOAD_TOKEN=self.token,
                REMOTE_ADDR="192.0.2.10", HTTP_X_REAL_IP="203.0.113.22")
            self.assertEqual(limited.status_code, 429)

    @patch.dict("os.environ", {"OUTSOURCING_UPLOAD_ENTRY_URL": "https://example.test/photo-entry/", "OUTSOURCING_UPLOAD_WECHAT_RULE_READY": "1"})
    def test_external_qr_is_configuration_dependent_and_stable(self):
        data = self.client.get(self.code_url).data
        self.assertTrue(data["wechat_ready"])
        self.assertEqual(data["entry_url"], "https://example.test/photo-entry/?token=" + self.token)


class MaterialPhotoCodeMigrationTests(TransactionTestCase):
    def test_existing_materials_receive_distinct_stable_codes(self):
        executor = MigrationExecutor(connection)
        before = [("outsourcing", "0004_pdfimportjob_owner")]
        after = [("outsourcing", "0006_rename_legacy_tables")]
        executor.migrate(before)
        try:
            apps = executor.loader.project_state(before).apps
            factory = apps.get_model("outsourcing", "OutsourcingFactory").objects.create(name="迁移测试厂", processes=["forging"])
            order = apps.get_model("outsourcing", "OutsourcingOrder").objects.create(code="迁移批次", steps=["forging"])
            ingots = apps.get_model("outsourcing", "OutsourcingIngot")
            for index in range(3):
                ingots.objects.create(code=f"迁移材料{index}", order=order, factory=factory, current_weight=100)
            executor = MigrationExecutor(connection)
            executor.migrate(after)
            codes = list(OutsourcingIngot.objects.values_list("photo_code", flat=True))
            self.assertEqual(len(codes), 3)
            self.assertEqual(len(set(codes)), 3)
            self.assertTrue(all(len(code) == 43 for code in codes))
            MigrationExecutor(connection).migrate(after)
            self.assertEqual(codes, list(OutsourcingIngot.objects.values_list("photo_code", flat=True)))
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
        self.assertEqual(set(OutsourcingIngot.objects.values_list("factory", flat=True)), {"迁移测试厂"})
        self.assertNotIn("outsourcing_outsourcingfactory", connection.introspection.table_names())
