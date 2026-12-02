from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.accounts.permissions import Administrator
from common.credential_store import CredentialStorageError, public_credentials, update_credentials
from common.deepseek_client import DeepSeekError
from common.deepseek_credentials import get_deepseek_config, selectable_models, set_deepseek_model


def _public_ai_status():
    config = get_deepseek_config()
    models, models_error = [], ""
    try:
        models = selectable_models(current=config.model, fetch_remote=config.configured)
    except DeepSeekError as error:
        models_error = str(error)
    return {
        "configured": config.configured,
        "model": config.model,
        "models": models,
        "models_error": models_error,
        "base_url": config.base_url,
        "credential_storage": "linux_env.sh",
    }


@api_view(["GET", "POST"])
@permission_classes([Administrator])
def credentials_config(request):
    if request.method == "GET":
        return Response({"deepseek": public_credentials()["deepseek"]})
    deepseek = request.data.get("deepseek") if isinstance(request.data.get("deepseek"), dict) else {}
    try:
        update_credentials(deepseek=deepseek)
    except ValueError as error:
        return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
    except CredentialStorageError as error:
        return Response({"detail": str(error)}, status=status.HTTP_502_BAD_GATEWAY)
    return Response({"deepseek": public_credentials()["deepseek"]})


@api_view(["POST"])
@permission_classes([Administrator])
def ai_model(request):
    try:
        set_deepseek_model(request.data.get("model"))
    except ValueError as error:
        return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
    except CredentialStorageError as error:
        return Response({"detail": str(error)}, status=status.HTTP_502_BAD_GATEWAY)
    return Response(_public_ai_status())
