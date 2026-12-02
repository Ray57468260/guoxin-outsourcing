import tempfile
from pathlib import Path
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase
from ..models import UserAccess
from ..users import update_user


class ModuleAccessTests(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user(username="module-admin", password="AdminPassword123!")
        UserAccess.objects.create(user=self.admin, role="admin", modules=["outsourcing"])
        self.user = User.objects.create_user(username="outsourcing-user", password="UserPassword123!")
        UserAccess.objects.create(user=self.user, role="operator", modules=["outsourcing"])
        self.client.force_authenticate(self.user)

    def test_module_permission_and_media_isolation(self):
        self.assertEqual(self.client.get("/api/outsourcing/workspace/").status_code, 200)
        update_user(self.admin, self.user.pk, {"role": "viewer", "modules": []})
        self.assertEqual(self.client.get("/api/outsourcing/workspace/").status_code, 403)
        with tempfile.TemporaryDirectory() as media_dir:
            for directory in ["outsourcing", "quality_documents"]:
                folder = Path(media_dir) / directory
                folder.mkdir()
                (folder / "original.txt").write_bytes(b"secret")
            with override_settings(MEDIA_ROOT=media_dir):
                self.assertEqual(self.client.get("/media/outsourcing/original.txt").status_code, 403)
                self.assertEqual(self.client.get("/media/attachments/original.txt").status_code, 404)
                update_user(self.admin, self.user.pk, {"role": "viewer", "modules": ["outsourcing"]})
                self.assertEqual(self.client.get("/media/outsourcing/original.txt").status_code, 200)
