from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import UserAccess
from apps.accounts.testing import AdminAPITestCase
def options(**extra):
    return {"secret_id": "id", "secret_key": "key", "region": "ap-shanghai", "bucket": "test-1250000000", "domain": "", "url_ttl": 300, **extra}
from common.cos_storage import CosStorage, CosStorageError
from ..models import OutsourcingCapture, OutsourcingIngot, OutsourcingOrder, PdfImportJob


@override_settings(STORAGES={"default": {"BACKEND": "common.cos_storage.CosStorage"}})
class CosMediaTests(AdminAPITestCase):
    def setUp(self):
        override = override_settings(COS_STORAGE=options())
        override.enable()
        self.addCleanup(override.disable)
        order = OutsourcingOrder.objects.create(code="COS-ORDER", steps=["forging"])
        ingot = OutsourcingIngot.objects.create(order=order, code="COS-MATERIAL", furnace="H", factory="加工厂")
        self.capture = OutsourcingCapture.objects.create(ingot=ingot, version=1, mode="screenshot",
            process="forging", process_pass=1, fingerprint="cos-test", photo=f"outsourcing/{ingot.pk}/photo.jpg")
        self.url = f"/api/outsourcing/captures/{self.capture.pk}/photos/watermark/"

    def test_signed_redirect_requires_same_module_permissions(self):
        link = "https://example.cos.test/photo?temporary-signature"
        with patch.object(CosStorage, "exists", return_value=True), patch.object(CosStorage, "temporary_url", return_value=link) as signer:
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 302, response.content)
            self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual(response["Location"], link)
            calls = signer.call_count
            self.assertEqual(APIClient().get(self.url).status_code, 401)
            user = get_user_model().objects.create_user(username="cos-oa-reader")
            UserAccess.objects.create(user=user, role="viewer", modules=["oa"])
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(signer.call_count, calls)

    def test_contract_download_url_is_protected_and_delete_uses_cos(self):
        contract = Contract.objects.create(code="COS-CONTRACT", name="测试合同")
        item = Attachment.objects.create(contract=contract, file=f"attachments/{contract.pk}/file.pdf",
                                         original_name="合同原件.pdf")
        url = f"/api/attachments/{item.pk}/"
        with patch.object(CosStorage, "exists", return_value=True), patch.object(CosStorage, "temporary_url", return_value=
            "https://example.cos.test/source.pdf") as signer, patch.object(CosStorage, "delete") as remove:
            self.assertEqual(self.client.get(url).status_code, 302)
            self.assertEqual(signer.call_args.kwargs["filename"], "合同原件.pdf")
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.delete(url).status_code, 204)
                remove.assert_not_called()
            remove.assert_called_once_with(item.file.name)

    def test_sts_error_is_reported_in_chinese_without_sensitive_details(self):
        with patch.object(CosStorage, "exists", return_value=True), patch.object(CosStorage, "temporary_url",
            side_effect=CosStorageError("COS 临时授权失败，请稍后重试。")):
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 502)
            self.assertEqual(response.json(), {"detail": "COS 临时授权失败，请稍后重试。"})

    def test_cos_failures_never_serve_an_existing_local_attachment(self):
        with TemporaryDirectory() as root, override_settings(MEDIA_ROOT=root):
            local = Path(root) / self.capture.photo.name
            local.parent.mkdir(parents=True)
            local.write_bytes(b"local attachment")
            for status, behavior in [(404, {"return_value": False}),
                                     (502, {"side_effect": CosStorageError("COS 连接失败。")})]:
                with self.subTest(status=status), patch.object(CosStorage, "exists", **behavior), \
                     patch.object(CosStorage, "_open") as read, patch.object(CosStorage, "temporary_url") as signer:
                    response = self.client.get(self.url)
                    self.assertEqual(response.status_code, status)
                    self.assertIn("detail", response.json())
                    read.assert_not_called()
                    signer.assert_not_called()
            self.assertEqual(local.read_bytes(), b"local attachment")

    def test_partial_attachment_upload_rolls_back_rows_and_new_cos_objects(self):
        contract = Contract.objects.create(code="COS-ROLLBACK", name="上传回滚")
        with patch.object(CosStorage, "exists", return_value=False), patch.object(CosStorage, "_save",
            side_effect=["attachments/rollback/first.pdf", CosStorageError("COS 上传失败。")]), patch.object(CosStorage, "delete") as remove:
            response = self.client.post(f"/api/contracts/{contract.pk}/attachments/", {"files": [
                SimpleUploadedFile("first.pdf", b"first"), SimpleUploadedFile("second.pdf", b"second")]}, format="multipart")
            self.assertEqual(response.status_code, 502)
            self.assertFalse(contract.attachments.exists())
            remove.assert_called_once_with("attachments/rollback/first.pdf")

    def test_pdf_source_links_keep_owner_check_and_generic_media_path_is_blocked(self):
        owner = get_user_model().objects.create_user(username="cos-pdf-owner")
        reader = get_user_model().objects.create_user(username="cos-pdf-reader")
        UserAccess.objects.create(user=reader, role="operator", modules=["outsourcing"])
        job = PdfImportJob.objects.create(owner=owner, filename="source.pdf", source_file="pdf_import_jobs/source.pdf",
            file_size=1, page_count=1, sha256="0" * 64, expires_at=timezone.now() + timedelta(hours=1))
        self.client.force_authenticate(reader)
        with patch.object(CosStorage, "temporary_url") as signer:
            self.assertEqual(self.client.get(f"/api/outsourcing/pdf-import/jobs/{job.pk}/source/").status_code, 404)
            self.client.force_login(self.auth_user)
            self.assertEqual(self.client.get("/media/pdf_import_jobs/source.pdf").status_code, 403)
            signer.assert_not_called()
