"""业务视图通过权限检查后调用的附件响应。"""
from django.http import HttpResponseRedirect, JsonResponse

from .cos_storage import CosStorageError


def media_response(field, *, filename="", as_attachment=False):
    try:
        if not field or not field.name:
            raise FileNotFoundError
        if not field.storage.exists(field.name):
            raise FileNotFoundError
        url = field.storage.temporary_url(field.name, filename=filename, as_attachment=as_attachment)
        response = HttpResponseRedirect(url)
    except CosStorageError as error:
        response = JsonResponse({"detail": str(error)}, status=502)
    except (FileNotFoundError, ValueError, OSError):
        response = JsonResponse({"detail": "附件文件不存在，请联系管理员。"}, status=404)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response
