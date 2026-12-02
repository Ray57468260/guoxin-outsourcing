import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings


class FrontendEntryTests(SimpleTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.dist = Path(self.directory.name)
        self.settings_override = override_settings(FRONTEND_DIST=self.dist)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

    def read_index(self, url="/"):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        try:
            body = b"".join(response.streaming_content)
        finally:
            response.close()
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("no-cache", response["Cache-Control"])
        self.assertEqual(response["Content-Type"], "text/html; charset=utf-8")
        return body

    def test_rebuild_changes_asset_references_without_restarting_server(self):
        index = self.dist / "index.html"
        old = '<script src="/static/assets/index-old.js"></script>'
        new = '<script src="/static/assets/index-new.js"></script>'
        index.write_text(old, encoding="utf-8")
        self.assertEqual(self.read_index(), old.encode())
        index.write_text(new, encoding="utf-8")
        self.assertEqual(self.read_index(), new.encode())
        self.assertEqual(self.read_index("/photo-entry/"), new.encode())

    def test_build_created_after_startup_is_available(self):
        self.assertEqual(self.client.get("/").status_code, 404)
        (self.dist / "index.html").write_text("<html>ready</html>", encoding="utf-8")
        self.assertEqual(self.read_index(), b"<html>ready</html>")

    def test_head_is_supported_but_post_does_not_return_spa(self):
        (self.dist / "index.html").write_text("<html>ready</html>", encoding="utf-8")
        head = self.client.head("/")
        self.assertEqual(head.status_code, 200)
        self.assertIn("no-store", head["Cache-Control"])
        head.close()
        self.assertEqual(self.client.post("/", {}).status_code, 405)
