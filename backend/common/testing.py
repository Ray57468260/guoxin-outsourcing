"""附件回归测试的隔离存储；仅由 Django 测试运行器加载。"""
from tempfile import TemporaryDirectory
from urllib.parse import quote

from django.conf import settings
from django.core.files.storage import FileSystemStorage, InMemoryStorage
from django.test import override_settings
from django.test.runner import DiscoverRunner


class TemporaryUrlMixin:
    def temporary_url(self, name, *, filename="", as_attachment=False):
        return "https://cos.test/" + quote(name, safe="/")


class TestFileStorage(TemporaryUrlMixin, FileSystemStorage):
    pass


class TestMemoryStorage(TemporaryUrlMixin, InMemoryStorage):
    pass


class MediaTestRunner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self.media_directory = TemporaryDirectory(prefix="guoxin-test-media-")
        self.storage_override = override_settings(
            MEDIA_ROOT=self.media_directory.name,
            STORAGES={**settings.STORAGES, "default": {"BACKEND": "common.testing.TestFileStorage"}},
        )
        self.storage_override.enable()

    def teardown_test_environment(self, **kwargs):
        try:
            self.storage_override.disable()
            self.media_directory.cleanup()
        finally:
            super().teardown_test_environment(**kwargs)
