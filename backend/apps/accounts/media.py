import posixpath
from types import SimpleNamespace

from django.core.files.storage import default_storage
from django.http import JsonResponse

from common.media import media_response
from .permissions import has_module, password_change_required, role_of


def protected_media(request, path):
    if not role_of(request.user):
        return JsonResponse({"detail": "请先登录。", "code": "not_authenticated"}, status=401)
    if password_change_required(request.user):
        return JsonResponse({"detail": "请先修改初始密码。"}, status=403)
    normalized = posixpath.normpath("/" + path.replace("\\", "/")).lstrip("/")
    directory = normalized.split("/", 1)[0].rstrip(" .").casefold()
    if directory == "pdf_import_jobs":
        return JsonResponse({"detail": "请从原识别任务查看文件。"}, status=403)
    if any(part.rstrip(" .") == "" or ":" in part for part in normalized.split("/")):
        return JsonResponse({"detail": "附件路径无效。"}, status=404)
    module = {"outsourcing": "outsourcing", "quality_documents": "outsourcing"}.get(directory)
    if module is None:
        return JsonResponse({"detail": "附件路径无效。"}, status=404)
    if role_of(request.user) != "admin" and not has_module(request.user, module):
        return JsonResponse({"detail": "当前账号未获授权访问此模块的附件。"}, status=403)
    return media_response(SimpleNamespace(storage=default_storage, name=normalized))
