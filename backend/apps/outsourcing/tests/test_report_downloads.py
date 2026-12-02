from django.contrib.auth import get_user_model
from unittest.mock import patch

from apps.accounts.models import UserAccess
from apps.accounts.testing import AdminAPITestCase

from ..models import OutsourcingIngot
from ..demo import seed_demo


class ReportDownloadTests(AdminAPITestCase):
    reports = (
        ("forging-report", "锻造", "forging-tracking-report"),
        ("hot-rolling-report", "热轧", "hot-rolling-tracking-report"),
        ("annealing-report", "固溶", "solution-treatment-tracking-report"),
        ("drawing-report", "拉拔", "drawing-tracking-report"),
    )

    @classmethod
    def setUpTestData(cls):
        seed_demo()
        cls.ingot = OutsourcingIngot.objects.select_related("order").first()

    def url(self, report):
        return f"/api/outsourcing/ingots/{self.ingot.pk}/{report}/"

    def test_all_reports_keep_json_preview_and_printable_download_contract(self):
        for endpoint, label, filename in self.reports:
            with self.subTest(report=endpoint):
                preview = self.client.get(self.url(endpoint), {"process_pass": 1})
                self.assertEqual(preview.status_code, 200, preview.data)
                self.assertEqual(preview.data["material_code"], self.ingot.code)
                self.assertEqual(preview.data["title"], "工艺记录表")
                self.assertNotIn("warnings", preview.data)
                process = {"forging-report": "forging", "hot-rolling-report": "hot-rolling",
                           "annealing-report": "annealing", "drawing-report": "cold-drawing"}[endpoint]
                sequence = self.ingot.order.steps.index(process) + 1
                detail = self.client.get(f"/api/outsourcing/ingots/{self.ingot.pk}/processes/{sequence}/").data
                fields = {field["key"]: field for group in preview.data["field_groups"]
                          for row in group["rows"] for field in row}
                self.assertEqual(set(fields), set(detail["values"]) | {
                    "performed_at", "operator", "input_weight", "output_weight", "loss", "note"})
                for key in detail["values"]:
                    self.assertEqual(fields[key]["label"], detail["field_labels"][key])
                self.assertNotIn("Content-Disposition", preview)

                download = self.client.get(self.url(endpoint), {"process_pass": 1, "download": "html"})
                self.assertEqual(download.status_code, 200)
                self.assertEqual(download["Content-Type"], "text/html; charset=utf-8")
                self.assertEqual(download["Content-Disposition"], f'attachment; filename="{filename}.html"')
                self.assertContains(download, preview.data["title"])
                self.assertContains(download, self.ingot.code)
                self.assertContains(download, "<th>附件图片</th>")
                for field in fields.values():
                    self.assertContains(download, field["label"])
                if preview.data.get("photos"):
                    self.assertContains(download, "data:image/")

    def test_downloads_validate_process_pass_before_rendering(self):
        for endpoint, _, _ in self.reports:
            with self.subTest(report=endpoint):
                response = self.client.get(self.url(endpoint), {"process_pass": 0, "download": "html"})
                self.assertEqual(response.status_code, 400)
                self.assertIn("detail", response.data)
                self.assertNotIn("Content-Disposition", response)

    def test_failed_attachment_read_never_downloads_an_online_only_report(self):
        from ..models import OutsourcingCapture

        OutsourcingCapture.objects.create(
            ingot=self.ingot, version=1, process="forging", process_pass=1,
            mode="screenshot", fingerprint="failed-report-photo", photo="outsourcing/missing.jpg",
        )
        for error in [FileNotFoundError("private-path"), OSError("private-detail")]:
            with self.subTest(error=type(error)), patch(
                "django.db.models.fields.files.FieldFile.open", side_effect=error,
            ):
                response = self.client.get(self.url("forging-report"), {"process_pass": 1, "download": "html"})
                self.assertEqual(response.status_code, 500)
                self.assertIn("附件读取失败", response.data["detail"])
                self.assertNotIn("private", str(response.data))
                self.assertNotIn("Content-Disposition", response)

    def test_saved_legacy_report_titles_are_normalized_without_rewriting_records(self):
        from ..models import (
            ProcessTrackingRecord,
        )
        for endpoint, label, _ in self.reports:
            with self.subTest(report=endpoint):
                data = self.client.get(self.url(endpoint), {"process_pass": 1}).data
                data["title"] = f"{label}工艺跟踪记录表"
                record, _ = ProcessTrackingRecord.objects.update_or_create(
                    process="cold-drawing" if endpoint == "drawing-report" else endpoint.removesuffix("-report"),
                    ingot=self.ingot, process_pass=1, defaults={"data": data},
                )
                preview = self.client.get(self.url(endpoint), {"process_pass": 1})
                self.assertEqual(preview.status_code, 200)
                self.assertEqual(preview.data["title"], "工艺记录表")
                download = self.client.get(self.url(endpoint), {"process_pass": 1, "download": "html"})
                self.assertContains(download, "<title>工艺记录表</title>")
                self.assertContains(download, "<h1>工艺记录表</h1>")
                self.assertNotContains(download, 'class="warnings"')
                record.refresh_from_db()
                self.assertEqual(record.data["title"], f"{label}工艺跟踪记录表")

    def test_downloads_require_login_and_outsourcing_module_but_allow_readers(self):
        self.client.force_authenticate(user=None)
        for endpoint, _, _ in self.reports:
            self.assertEqual(self.client.get(self.url(endpoint), {"download": "html"}).status_code, 401)

        user = get_user_model().objects.create_user(username="report-reader")
        access = UserAccess.objects.create(user=user, role="viewer", modules=["oa"])
        self.client.force_authenticate(user=user)
        for endpoint, _, _ in self.reports:
            self.assertEqual(self.client.get(self.url(endpoint), {"download": "html"}).status_code, 403)

        access.modules = ["outsourcing"]
        access.save(update_fields=["modules"])
        for endpoint, _, _ in self.reports:
            response = self.client.get(self.url(endpoint), {"process_pass": 1, "download": "html"})
            self.assertEqual(response.status_code, 200)
