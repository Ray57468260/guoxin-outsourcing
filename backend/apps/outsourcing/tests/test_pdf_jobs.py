import copy
import json
from datetime import timedelta
from unittest.mock import patch

import fitz
from django.core.files.base import ContentFile
from django.test import override_settings
from django.utils import timezone
from apps.accounts.testing import AdminAPITestCase as APITestCase

from common.deepseek_client import DeepSeekError
from ..models import PdfImportJob, ProductionOrder, OutsourcingRecord
from ..pdf_import import jobs as pdf_jobs
from ..pdf_import import recognition
from ..tasks import recognize_pdf
from . import test_pdf_import


@override_settings(STORAGES={"default": {"BACKEND": "common.testing.TestMemoryStorage"}}, PDF_IMPORT_BATCH_PAGES=2)
class PdfJobTests(APITestCase):
    def setUp(self):
        test_pdf_import.PdfImportTests.setUp(self)

    def create(self):
        with patch("apps.outsourcing.tasks.recognize_pdf.apply_async") as dispatch:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post("/api/outsourcing/pdf-import/jobs/",
                    {"quality_file": test_pdf_import.PdfImportTests.upload(self)}, format="multipart")
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(dispatch.call_count, 1)
        return PdfImportJob.objects.get(pk=response.data["id"])

    def evidence(self, start, end):
        return [{"page": number, "text": f"实际记录第{number}页", "model": "deepseek-flash"}
                for number in range(start, end + 1)]

    def run_successfully(self, job):
        with patch.object(pdf_jobs, "DeepSeekClient") as client, \
             patch.object(recognition, "read_page_batch", side_effect=lambda client, blob, start, end: self.evidence(start, end)), \
             patch.object(recognition, "assemble_draft", return_value=(copy.deepcopy(self.draft), "deepseek-flash")):
            client.return_value.config.model = "deepseek-flash"
            pdf_jobs.run(job.pk, str(job.run_id))
        job.refresh_from_db()

    def test_upload_only_enqueues_and_status_survives_another_request(self):
        job = self.create()
        self.assertEqual(job.state, "queued")
        self.assertFalse(ProductionOrder.objects.exists())
        response = self.client.get(f"/api/outsourcing/pdf-import/jobs/{job.pk}/")
        self.assertEqual(response.data["completed_pages"], 0)
        self.assertEqual(response.data["page_count"], 3)
        source = self.client.get(response.data["source_url"])
        self.assertEqual(source.status_code, 302)
        self.assertTrue(source["Location"].startswith("https://cos.test/"))
        with job.source_file.open("rb") as original:
            self.assertEqual(original.read(), self.pdf)

    def test_batched_recognition_has_original_page_numbers_and_complete_evidence(self):
        job = self.create()
        with patch.object(pdf_jobs, "DeepSeekClient") as client:
            client.return_value.config.model = "deepseek-flash"
            client.return_value.chat.side_effect = [
                {"content": json.dumps({"pages": self.evidence(1, 2)}), "model": "deepseek-flash"},
                {"content": json.dumps({"pages": self.evidence(3, 3)}), "model": "deepseek-flash"},
                {"content": json.dumps(self.draft), "model": "deepseek-flash"},
            ]
            pdf_jobs.run(job.pk, str(job.run_id))
            calls = client.return_value.chat.call_args_list
        self.assertEqual(len(calls), 3)
        second = calls[1].args[0][1]["content"]
        self.assertIn({"type": "text", "text": "原件第3页"}, second)
        self.assertEqual(sum(item["type"] == "image_url" for item in second), 1)
        self.assertIn("实际记录第1页", calls[2].args[0][1]["content"][0]["text"])
        job.refresh_from_db()
        self.assertEqual((job.state, job.completed_pages), ("ready", 3))
        self.assertEqual(len(job.result["draft"]["operations"]), 3)
        self.assertFalse(ProductionOrder.objects.exists())

    def test_retry_resumes_completed_pages_and_old_generation_cannot_write(self):
        job = self.create()
        with patch.object(pdf_jobs, "DeepSeekClient"), \
             patch.object(recognition, "read_page_batch", side_effect=[self.evidence(1, 2), DeepSeekError("网络中断")]):
            with self.assertRaises(DeepSeekError):
                pdf_jobs.run(job.pk, str(job.run_id))
        old_run = str(job.run_id)
        pdf_jobs.record_failure(job.pk, old_run, DeepSeekError("网络中断"))
        job.refresh_from_db()
        self.assertEqual((job.state, job.completed_pages), ("failed", 2))
        with patch("apps.outsourcing.tasks.recognize_pdf.apply_async"), self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(f"/api/outsourcing/pdf-import/jobs/{job.pk}/retry/", {})
        self.assertEqual(response.status_code, 202)
        job.refresh_from_db()
        with patch.object(pdf_jobs, "DeepSeekClient"), \
             patch.object(recognition, "read_page_batch", return_value=self.evidence(3, 3)) as read, \
             patch.object(recognition, "assemble_draft", return_value=(self.draft, "deepseek-flash")):
            pdf_jobs.run(job.pk, old_run)
            read.assert_not_called()
            pdf_jobs.run(job.pk, str(job.run_id))
        self.assertEqual(read.call_args.args[2:], (3, 3))
        self.assertEqual(pdf_jobs.record_failure(job.pk, old_run, RuntimeError("old worker")), 0)
        job.refresh_from_db()
        self.assertEqual(job.state, "ready")

    def test_confirm_reuses_original_file_and_is_idempotent(self):
        job = self.create()
        self.run_successfully(job)
        draft = copy.deepcopy(job.result["draft"])
        draft["operations"][0]["records"][0]["values"]["hold_temperature_c"] = "1150"
        url = f"/api/outsourcing/pdf-import/jobs/{job.pk}/confirm/"
        response = self.client.post(url, {"draft": draft}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        again = self.client.post(url, {"draft": draft}, format="json")
        self.assertEqual(again.data["id"], response.data["id"])
        self.assertEqual(ProductionOrder.objects.count(), 1)
        self.assertEqual(OutsourcingRecord.objects.count(), 3)
        provenance = ProductionOrder.objects.get().quality_data
        self.assertEqual(len(provenance["extraction"]["page_evidence"]), 3)
        self.assertEqual(provenance["extraction"]["extracted"]["operations"][0]["records"][0]["values"]["hold_temperature_c"], "1160")
        self.assertEqual(provenance["reviewed_data"]["operations"][0]["records"][0]["values"]["hold_temperature_c"], "1150")

    def test_invalid_confirmation_keeps_ready_job_and_no_business_data(self):
        job = self.create()
        self.run_successfully(job)
        response = self.client.post(f"/api/outsourcing/pdf-import/jobs/{job.pk}/confirm/", {"draft": {}}, format="json")
        self.assertEqual(response.status_code, 400)
        job.refresh_from_db()
        self.assertEqual(job.state, "ready")
        self.assertFalse(ProductionOrder.objects.exists())

    def test_late_failure_restores_job_and_cleans_generated_files(self):
        job = self.create()
        self.run_successfully(job)
        storage = job.source_file.storage
        def stored_files(folder=""):
            directories, files = storage.listdir(folder)
            paths = {f"{folder}/{name}" for name in files}
            for directory in directories:
                paths.update(stored_files(f"{folder}/{directory}".strip("/")))
            return paths
        before = stored_files()
        with patch("apps.outsourcing.pdf_import.persistence.refresh_record", side_effect=RuntimeError("rollback")):
            with self.assertRaises(RuntimeError):
                pdf_jobs.confirm(job.pk, job.result["draft"])
        job.refresh_from_db()
        self.assertEqual(job.state, "ready")
        self.assertTrue(storage.exists(job.source_file.name))
        self.assertFalse(ProductionOrder.objects.exists())
        self.assertEqual(stored_files(), before)

    def test_queue_unavailable_is_visible_and_retryable(self):
        with patch("apps.outsourcing.tasks.recognize_pdf.apply_async", side_effect=OSError("offline")):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post("/api/outsourcing/pdf-import/jobs/",
                    {"quality_file": test_pdf_import.PdfImportTests.upload(self)}, format="multipart")
        job = PdfImportJob.objects.get(pk=response.data["id"])
        self.assertEqual(job.state, "failed")
        self.assertIn("后台队列暂不可用", self.client.get(f"/api/outsourcing/pdf-import/jobs/{job.pk}/").data["detail"])

    def test_stale_worker_can_be_retried_and_expired_files_are_cleaned(self):
        job = self.create()
        PdfImportJob.objects.filter(pk=job.pk).update(state="running", updated_at=timezone.now() - timedelta(minutes=16))
        self.assertEqual(pdf_jobs.get_job(job.pk).state, "failed")
        PdfImportJob.objects.filter(pk=job.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.get(f"/api/outsourcing/pdf-import/jobs/{job.pk}/").status_code, 400)
        path, storage = job.source_file.name, job.source_file.storage
        self.assertEqual(pdf_jobs.cleanup_expired(), 1)
        self.assertFalse(storage.exists(path))

    def test_duplicate_delivery_does_not_repeat_recognition(self):
        job = self.create()
        self.run_successfully(job)
        with patch.object(pdf_jobs, "DeepSeekClient") as client:
            pdf_jobs.run(job.pk, str(job.run_id))
        client.assert_not_called()

    def test_missing_page_evidence_never_produces_a_draft(self):
        job = self.create()
        with patch.object(pdf_jobs, "DeepSeekClient") as client:
            client.return_value.chat.return_value = {"content": '{"pages": []}', "model": "deepseek-flash"}
            recognize_pdf.run(str(job.pk), str(job.run_id))
        job.refresh_from_db()
        self.assertEqual(job.state, "failed")
        self.assertEqual(job.result, {})
        self.assertFalse(ProductionOrder.objects.exists())

    def test_transient_failure_sets_retry_state_and_schedules_retry(self):
        job = self.create()
        with patch.object(pdf_jobs, "DeepSeekClient"), \
             patch.object(recognition, "read_page_batch", side_effect=DeepSeekError("暂时不可用")), \
             patch.object(recognize_pdf, "retry", side_effect=RuntimeError("retry scheduled")) as retry:
            with self.assertRaisesRegex(RuntimeError, "retry scheduled"):
                recognize_pdf.run(str(job.pk), str(job.run_id))
        job.refresh_from_db()
        self.assertEqual(job.state, "retrying")
        self.assertEqual(retry.call_args.kwargs["countdown"], 15)

    def test_upload_rejects_documents_beyond_one_hundred_pages(self):
        with fitz.open() as document:
            for _ in range(101):
                document.new_page()
            self.pdf = document.tobytes()
        response = self.client.post("/api/outsourcing/pdf-import/jobs/",
            {"quality_file": test_pdf_import.PdfImportTests.upload(self)}, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(PdfImportJob.objects.exists())

    def test_ready_job_confirmation_keeps_its_own_lifetime(self):
        job = self.create()
        self.run_successfully(job)
        after_three_hours = timezone.now().timestamp() + timedelta(hours=3).total_seconds()
        with patch("django.core.signing.time.time", return_value=after_three_hours):
            response = self.client.post(f"/api/outsourcing/pdf-import/jobs/{job.pk}/confirm/",
                {"draft": job.result["draft"]}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(ProductionOrder.objects.count(), 1)

    def test_confirmation_rejects_a_changed_stored_original(self):
        job = self.create()
        self.run_successfully(job)
        job.source_file.save("changed.pdf", ContentFile(b"changed original"))
        response = self.client.post(f"/api/outsourcing/pdf-import/jobs/{job.pk}/confirm/",
            {"draft": job.result["draft"]}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("原始文件已变化", response.data["detail"])
        job.refresh_from_db()
        self.assertEqual(job.state, "ready")
        self.assertFalse(ProductionOrder.objects.exists())
