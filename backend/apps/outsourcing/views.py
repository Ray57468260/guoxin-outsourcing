import base64
import re
from functools import wraps

from django.db import IntegrityError, OperationalError
from django.http import HttpResponse
from django.template.loader import render_to_string
from rest_framework.decorators import api_view, permission_classes
from apps.accounts.permissions import Administrator, AdministratorWrite, has_module, role_of
from rest_framework.response import Response
from rest_framework.exceptions import APIException
from common.media import media_response

from .models import OutsourcingCapture, OutsourcingCaptureImage, OutsourcingOrder, ProductionOrder
from .photos import captures as photos
from . import constants
from . import demo as sample_data
from .orders import factories as factory_assignments
from .reports import payloads
from .orders import production
from .processing import records as processing
from . import validation
from .reports import workspace as overview
from .processing import recognition as screenshot
from .processing import drawing as drawing_tracking
from .processing import forging as forging_tracking
from .orders import entry as order_entry
from . import pdf_import
from .pdf_import import jobs as pdf_jobs
from .processing import editing as detail_edit
from .processing import progress


@api_view(["POST"])
def mock_scan(request):
    if not isinstance(request.data, dict):
        validation.fail("请求内容必须为表单对象。")
    return Response(screenshot.scan(request.data))


def outsourcing_errors(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            if request.method == "POST" and not isinstance(request.data, dict):
                validation.fail("请求内容必须为表单对象。")
            return view(request, *args, **kwargs)
        except IntegrityError:
            return Response({"detail": "照片或报工已被处理，请刷新后重试。"}, status=409)
        except OperationalError as error:
            if "locked" not in str(error).lower():
                raise
            return Response({"detail": "其他人正在更新加工记录，请刷新后重试。"}, status=409)
    return wrapped


@api_view(["GET"])
@outsourcing_errors
def workspace(request):
    return Response(overview.workspace(request.query_params.get("order")))


@api_view(["GET", "POST"])
@outsourcing_errors
def production_orders(request):
    if request.method == "POST":
        if request.data.get("source_contract_id") and not has_module(request.user, "oa"):
            return Response({"detail": "关联来源合同需要 合同台账模块权限。"}, status=403)
        return Response(production.production_order_payload(production.create_production_order(request.data)), status=201)
    return Response([production.production_order_payload(order) for order in ProductionOrder.objects.prefetch_related("operations")])


@api_view(["POST"])
@outsourcing_errors
def batches(request):
    data = request.data
    if "payload" in data:
        data = validation.json_object(data["payload"])
    order = order_entry.create_batch(data, request.FILES.get("quality_file"))
    return Response({"id": str(order.pk), "code": order.code, "detail": "委外批次及材料已登记。"}, status=201)


@api_view(["POST"])
@outsourcing_errors
def pdf_import_preview(request):
    return Response(pdf_import.preview(request.FILES.get("quality_file")))


@api_view(["POST"])
@outsourcing_errors
def pdf_import_confirm(request):
    data = validation.json_object(request.data.get("payload", ""))
    order = pdf_import.confirm(data, request.FILES.get("quality_file"))
    return Response({"id": str(order.pk), "code": order.code, "detail": "PDF中的订单、材料及工艺履历已录入。"}, status=201)


@api_view(["POST"])
@outsourcing_errors
def pdf_job_create(request):
    job = pdf_jobs.create(request.FILES.get("quality_file"), owner=request.user)
    job.refresh_from_db()
    return Response(pdf_jobs.payload(job), status=202)


@api_view(["GET"])
def pdf_job_status(request, pk):
    return Response(pdf_jobs.payload(pdf_jobs.get_job(pk, user=request.user)))


@api_view(["POST"])
@outsourcing_errors
def pdf_job_retry(request, pk):
    job = pdf_jobs.retry(pk, user=request.user)
    job.refresh_from_db()
    return Response(pdf_jobs.payload(job), status=202)


@api_view(["POST"])
@outsourcing_errors
def pdf_job_confirm(request, pk):
    order = pdf_jobs.confirm(pk, request.data.get("draft"), user=request.user)
    return Response({"id": str(order.pk), "code": order.code, "detail": "PDF中的订单、材料及工艺履历已录入。"}, status=201)


@api_view(["GET"])
def pdf_job_source(request, pk):
    job = pdf_jobs.get_job(pk, user=request.user)
    return media_response(job.source_file, filename=job.filename)


@api_view(["POST"])
@outsourcing_errors
def link_production_order(request, pk):
    order = production.link_production_order(pk, request.data)
    return Response({"detail": "生产订单已关联。", **production.production_link(order)})


@api_view(["GET", "PATCH"])
@outsourcing_errors
def order_process_factories(request, pk):
    if request.method == "PATCH":
        return Response(factory_assignments.update_order_factories(pk, request.data))
    order = OutsourcingOrder.objects.filter(pk=pk).first()
    if not order:
        validation.fail("委外订单不存在。")
    return Response(factory_assignments.order_factory_payload(order))


@api_view(["POST"])
@permission_classes([Administrator])
@outsourcing_errors
def demo(request):
    created = sample_data.seed_demo()
    return Response({"created": created, "detail": "模拟数据已载入。" if created else "模拟数据已存在，保留已有报工。"})


@api_view(["GET"])
@outsourcing_errors
def demo_photo(request, pk, sequence, kind):
    if kind not in [*constants.PHOTO_KINDS, "watermark"]:
        return Response({"detail": "照片类型不存在。"}, status=404)
    ingot = validation.ingot_object(pk)
    response = HttpResponse(sample_data.demo_photo(ingot, sequence, kind), content_type="image/png")
    response["Cache-Control"] = "private, max-age=60"
    return response


@api_view(["POST"])
@outsourcing_errors
def captures(request):
    return Response(payloads.capture_payload(photos.create_capture(request.data, request.FILES)), status=201)


@api_view(["GET"])
def capture_photo(request, pk, kind):
    if kind not in [*constants.PHOTO_KINDS, "watermark"]:
        return Response({"detail": "照片类型不存在。"}, status=404)
    capture = OutsourcingCapture.objects.filter(pk=pk).first()
    if not capture:
        return Response({"detail": "照片不存在。"}, status=404)
    field = capture.photo if kind == "watermark" else getattr(capture, f"{kind}_photo")
    return media_response(field)


@api_view(["POST"])
@outsourcing_errors
def records(request):
    record = processing.record_processing(request.data)
    return Response(payloads.record_payload(record), status=201)


@api_view(["GET", "POST"])
@permission_classes([AdministratorWrite])
@outsourcing_errors
def process_detail(request, pk, sequence):
    if request.method == "GET":
        return Response(detail_edit.get_detail(pk, sequence))
    data = validation.json_object(request.data.get("payload", ""))
    return Response(detail_edit.save_detail(pk, sequence, data, request.FILES))


@api_view(["POST"])
@outsourcing_errors
def record_batch(request):
    records = processing.record_batch(request.data)
    return Response({"records": [payloads.record_payload(record) for record in sorted(records, key=lambda record: record.performed_at)]}, status=201)


@api_view(["GET", "POST"])
@permission_classes([Administrator])
@outsourcing_errors
def material_progress(request, pk):
    if request.method == "GET":
        return Response(progress.detail(pk))
    return Response(progress.adjust(pk, request.data, request.user))


@api_view(["POST"])
@outsourcing_errors
def assignments(request):
    factory_assignments.assign_factory(request.data)
    return Response({"detail": "钢锭已分派到所选工厂。"})


@api_view(["POST"])
@outsourcing_errors
def screenshot_upload(request):
    return Response(payloads.capture_payload(screenshot.upload(request.data, request.FILES)), status=201)


@api_view(["POST"])
@outsourcing_errors
def screenshot_recognize(request, pk):
    if OutsourcingCapture.objects.filter(pk=pk, materialphotosubmission__isnull=False).exists() and role_of(request.user) != "admin":
        return Response({"detail": "工人上报照片仅管理员可识别和审核。"}, status=403)
    return Response(payloads.capture_payload(screenshot.recognize(pk, request.data)))


@api_view(["POST"])
@outsourcing_errors
def operation_requirements(request, pk):
    return Response(drawing_tracking.update_requirements(pk, request.data))


def _photo_data_url(url):
    try:
        match = re.fullmatch(r"/api/outsourcing/captures/([^/]+)/photos/([^/]+)/", url or "")
        if match:
            capture = OutsourcingCapture.objects.filter(pk=match.group(1)).first()
            kind = match.group(2)
            field = (capture.photo if kind == "watermark" else getattr(capture, f"{kind}_photo", None)) if capture else None
            if field:
                with field.open("rb") as stream:
                    raw = stream.read()
                ext = field.name.rsplit(".", 1)[-1].lower()
                mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(ext, "image/png")
                return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
        match = re.fullmatch(r"/api/outsourcing/capture-images/([^/]+)/", url or "")
        if match:
            image = OutsourcingCaptureImage.objects.filter(pk=match.group(1)).first()
            if image and image.file:
                with image.file.open("rb") as stream:
                    raw = stream.read()
                ext = image.file.name.rsplit(".", 1)[-1].lower()
                mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(ext, "image/png")
                return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
        match = re.fullmatch(r"/api/outsourcing/demo-photos/([^/]+)/(\d+)/([^/]+)/", url or "")
        if match:
            ingot = validation.ingot_object(match.group(1))
            raw = sample_data.demo_photo(ingot, int(match.group(2)), match.group(3))
            return f"data:image/png;base64,{base64.b64encode(raw).decode('ascii')}"
    except (OSError, ValueError) as error:
        raise APIException("附件读取失败，无法生成离线工艺记录表，请重试或核对附件。") from error
    raise APIException("附件不存在或地址无效，无法生成离线工艺记录表。")


def _printable_photos(request, photos):
    labels = {"accepted": "已采用", "manual_saved": "管理员补图", "debug_saved": "待识别", "rejected": "需重拍"}
    items = []
    for index, photo in enumerate(photos or [], 1):
        url = photo.get("url", "")
        src = _photo_data_url(url)
        items.append({
            **photo,
            "index": index,
            "src": src,
            "status_label": labels.get(photo.get("status"), "未采用"),
        })
    return items


def _report_response(request, data, *, template, filename):
    if request.query_params.get("download") != "html":
        return Response(data)
    printable = {**data, "photos": _printable_photos(request, data.get("photos", []))}
    printable["batches"] = [{**batch, "photos": _printable_photos(request, batch["photos"])} for batch in data.get("batches", [])]
    response = HttpResponse(
        render_to_string(f"outsourcing/{template}.html", {"report": printable}),
        content_type="text/html; charset=utf-8",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}.html"'
    return response


@api_view(["GET"])
@outsourcing_errors
def drawing_report(request, pk, operation_id=None):
    data = drawing_tracking.report(pk, operation_id, process_pass=request.query_params.get("process_pass") if operation_id is None else None)
    return _report_response(request, data, template="drawing_report", filename="drawing-tracking-report")


@api_view(["GET"])
@outsourcing_errors
def forging_report(request, pk):
    data = forging_tracking.report(pk, request.query_params.get("process_pass"))
    return _report_response(request, data, template="forging_report", filename="forging-tracking-report")


@api_view(["GET"])
@outsourcing_errors
def hot_rolling_report(request, pk):
    data = forging_tracking.report(pk, request.query_params.get("process_pass"), process="hot-rolling")
    return _report_response(request, data, template="forging_report", filename="hot-rolling-tracking-report")


@api_view(["GET"])
@outsourcing_errors
def solution_treatment_report(request, pk):
    data = forging_tracking.report(pk, request.query_params.get("process_pass"), process="annealing")
    return _report_response(request, data, template="forging_report", filename="solution-treatment-tracking-report")


@api_view(["GET"])
def capture_image(request, pk):
    image = OutsourcingCaptureImage.objects.filter(pk=pk).first()
    if not image:
        return Response({"detail": "图片不存在。"}, status=404)
    return media_response(image.file)

