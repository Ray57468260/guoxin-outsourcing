from django.conf import settings
from django.contrib import admin
from django.http import FileResponse, Http404
from django.urls import include, path, re_path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from django.views.generic import RedirectView

from apps.accounts.media import protected_media
from apps.outsourcing.credentials import ai_model, credentials_config


@never_cache
@require_safe
def frontend_index(_request):
    try:
        index = (settings.FRONTEND_DIST / "index.html").open("rb")
    except FileNotFoundError:
        raise Http404("前端尚未构建，请先构建前端。")
    return FileResponse(index, content_type="text/html; charset=utf-8")


def frontend_icon(filename):
    def view(_request):
        candidates = [
            settings.FRONTEND_DIST / filename,
            settings.PROJECT_DIR / "frontend" / "public" / filename,
        ]
        for path in candidates:
            if path.exists():
                suffix = path.suffix.lower()
                content_type = "image/x-icon" if suffix == ".ico" else "image/png"
                return FileResponse(path.open("rb"), content_type=content_type)
        raise Http404()

    return view


urlpatterns = [
    path("admin/login/", RedirectView.as_view(url="/#/login", permanent=False)),
    path("admin/", admin.site.urls),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/outsourcing/", include("apps.outsourcing.urls")),
    path("api/credentials/", credentials_config),
    path("api/ai/model/", ai_model),
    path("favicon.ico", frontend_icon("favicon.ico")),
    path("favicon.png", frontend_icon("favicon.png")),
    path("apple-touch-icon.png", frontend_icon("apple-touch-icon.png")),
    path("media/<path:path>", protected_media),
    re_path(r"^(?!api/|admin/|media/|static/).*$", frontend_index),
]
