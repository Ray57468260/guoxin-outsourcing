"""扫码绑定材料、识别软件截图、自动保存过程数据。不会推进称重完工。"""
import base64
import hashlib
import json
import re
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.core import signing
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.outsourcing.models import OutsourcingCapture, OutsourcingCaptureImage
from common.deepseek_client import DeepSeekClient, DeepSeekError
from ..photos.captures import validate_photo
from ..orders.factories import photo_factory, bind_process_factory
from ..orders.production import operation_payload
from ..validation import fail, identifier, ingot_object
from .drawing import MEASUREMENT_LABELS, DRAWING_LABELS, archive_measurement
from .prompts import SCREENSHOT_PROMPT as PROMPT, prompt_snapshot
from .passes import (
    selection,
    operation_pass,
    pass_payload,
    sequence_for_pass,
)
from .forging import (
    FORGING_LABELS,
    ANNEALING_LABELS,
    archive_forging,
    refresh_record,
    process_config,
)


SALT = "outsourcing-screenshot-scan"
TIME_FIELDS = ("query_start", "curve_start", "curve_end", "cursor_at")
TIME_LABELS = dict(zip(TIME_FIELDS, ("查询起始时间", "曲线起始时间", "曲线结束时间", "光标时间")))
FIELDS = (*TIME_FIELDS, "temperature", "temperature_source", "material_text", "chart_title", "weight_kg")


def scan(data):
    ingot = ingot_object(data.get("ingot_id"))
    if data.get("process"):
        operation, number = selection(ingot, data["process"], data.get("process_pass", 1))
        sequence = sequence_for_pass(ingot.order.steps, data["process"], number)
        assignment = ingot.order.process_factories.filter(sequence=sequence).first()
        return {"token": signing.dumps({"ingot_id": str(ingot.pk), "order_id": str(ingot.order_id), "process": data["process"], "process_pass": number}, salt=SALT),
                "operation": operation_payload(operation) if operation else None,
                "processing": pass_payload(data["process"], number), "requirements": operation.requirements if operation else {},
                "ingot_id": str(ingot.pk), "material_code": ingot.code, "order_code": ingot.order.code,
                "production_order_code": ingot.order.production_order.code if ingot.order.production_order_id else "",
                "factory": assignment.factory if assignment else ""}
    if not ingot.order.production_order_id:
        fail("该材料尚未关联生产订单。")
    operation = ingot.order.production_order.operations.filter(sequence=ingot.completed_steps + 1).first()
    return {"token": signing.dumps({"ingot_id": str(ingot.pk), "operation_id": str(operation.pk) if operation else None}, salt=SALT),
            "operation": operation_payload(operation) if operation else None,
            "ingot_id": str(ingot.pk), "material_code": ingot.code,
            "production_order_code": ingot.order.production_order.code}


def read_scan(data):
    try:
        payload = signing.loads(str(data.get("scan_token", "")), salt=SALT, max_age=12 * 3600)
    except signing.BadSignature:
        fail("扫码信息无效或已过期，请重新模拟扫码。")
    ingot = ingot_object(payload["ingot_id"])
    if payload.get("order_id") and payload["order_id"] != str(ingot.order_id):
        fail("材料所属委外订单已变化，请重新扫码。")
    for key in ["process", "process_pass"]:
        if key in data and str(data[key]) != str(payload.get(key, "")):
            fail("工艺或加工次数与扫码绑定结果不一致。")
    if data.get("ingot_id") and str(data["ingot_id"]) != str(ingot.pk):
        fail("材料与扫码结果不一致，不能更改材料编号。")
    if data.get("material_code") and data["material_code"] != ingot.code:
        fail("材料编号与扫码结果不一致。")
    return ingot, payload


def bound_capture(pk, data):
    ingot, payload = read_scan(data)
    capture = OutsourcingCapture.objects.select_related("ingot__order__production_order", "operation").filter(
        pk=identifier(pk), ingot=ingot, mode__in=["screenshot", "measurement"]).first()
    if not capture:
        fail("截图不属于当前扫码材料。")
    if payload.get("process") and (capture.process != payload["process"] or capture.process_pass != payload["process_pass"]):
        fail("照片不属于本次加工，请核对工艺和次数。")
    return capture


def upload(data, files, *, requires_review=False):
    if data.get("debug_upload") in [True, "true", "1"]:
        fail("调试上传已移除，请使用管理员编辑补充原图。")
    ingot, payload = read_scan(data)
    if payload.get("process"):
        process = payload["process"]
        operation, number = selection(ingot, process, payload["process_pass"])
    else:
        operation = ingot.order.production_order.operations.filter(pk=payload.get("operation_id")).first() if ingot.order.production_order_id else None
        if not operation or operation.sequence != ingot.completed_steps + 1:
            fail("材料已完工或工序进度已变化，请重新扫码。")
        process, number = operation.process, operation_pass(operation)
    if data.get("operation_id") and (not operation or str(data["operation_id"]) != str(operation.pk)):
        fail("工序与扫码绑定结果不一致。")
    uploaded = files.getlist("photos")
    if not uploaded and files.get("photo"):
        uploaded = [files["photo"]]
    if not uploaded:
        fail("请上传加工照片。")
    if len(uploaded) > 8 or sum(item.size for item in uploaded) > 30 * 1024 * 1024:
        fail("一次最多上传8张图片，总大小不超过30MB，单张不超过10MB。")
    blobs = [validate_photo(item, max_side=8192) for item in uploaded]
    session_id = identifier(data["session_id"]) if data.get("session_id") else uuid.uuid4()
    fingerprint = hashlib.sha256(str(session_id).encode() + b"".join(hashlib.sha256(blob).digest() for blob, _ in blobs)).hexdigest()
    existing = OutsourcingCapture.objects.filter(session_id=session_id).first()
    if existing:
        if existing.ingot_id != ingot.pk or existing.process != process or existing.process_pass != number or existing.fingerprint != fingerprint:
            fail("该上传会话已绑定其他材料、工序或图片，请重新上传。")
        if data.get("factory") and str(data["factory"]) != existing.context.get("factory"):
            fail("该上传会话已绑定其他加工厂，请核对后重新上传。")
        return existing
    mode = "screenshot" if process in ["forging", "annealing", "hot-rolling"] else "measurement"
    if payload.get("process") == "cold-drawing":
        prompt_mode = "drawing"
    elif payload.get("process") in ["forging", "hot-rolling", "annealing"]:
        prompt_mode = process
    else:
        prompt_mode = mode
    sequence = sequence_for_pass(ingot.order.steps, process, number)
    factory = photo_factory(ingot, sequence, data.get("factory"))
    capture = OutsourcingCapture(ingot=ingot, operation=operation, version=ingot.version,
                                 mode=mode, process=process, process_pass=number, session_id=session_id, fingerprint=fingerprint,
                                 context={"recognition_prompt": prompt_snapshot(prompt_mode), "requirements": operation.requirements if operation else {}, "factory": factory, "furnace": ingot.furnace})
    if process in ["forging", "hot-rolling", "annealing", "cold-drawing"]:
        basic_key = "drawing_basic" if process == "cold-drawing" else process_config(process)["basic_key"]
        prior_record = ingot.records.filter(process=process).order_by("sequence")[number - 1:number].first()
        capture.context[basic_key] = {"material_code": ingot.code, "order_code": ingot.order.code,
                                     "processing_date": timezone.localdate(prior_record.performed_at).isoformat() if prior_record else ""}
    saved = []
    if requires_review:
        capture.context["requires_review"] = True
    try:
        with transaction.atomic():
            bind_process_factory(ingot.order, sequence, factory)
            capture.photo.save(f"photo.{blobs[0][1]}", ContentFile(blobs[0][0]), save=False)
            saved.append(capture.photo)
            capture.save()
            for index, (blob, extension) in enumerate(blobs[1:], 2):
                image = OutsourcingCaptureImage(capture=capture, position=index)
                image.file.save(f"photo.{extension}", ContentFile(blob), save=False)
                saved.append(image.file)
                image.save()
            refresh_record(capture)
    except Exception:
        for field in saved:
            field.delete(save=False)
        raise
    return capture



def recognize(pk, data):
    capture = bound_capture(pk, data)
    if capture.archived_at:
        return refresh_record(capture)
    # 历史调试上传可能保留被拒绝的识别结果，重试时必须重新识别。
    if capture.recognized and capture.recognition_status != "debug_saved":
        if capture.context.get("requires_review"):
            return capture
        return refresh_record(archive(capture, capture.recognized))
    measurement = capture.mode == "measurement"
    field_names = list(MEASUREMENT_LABELS) if measurement else FIELDS
    prompt = capture.context.get("recognition_prompt")
    if not prompt:
        # 兼容旧上传：首次识别时固化，后续失败重试不随模板更新变化。
        prompt = prompt_snapshot(capture.mode)
        capture.context["recognition_prompt"] = prompt
        capture.save(update_fields=["context"])
    if prompt["id"] == "processing-drawing":
        field_names = list(DRAWING_LABELS)
    elif prompt["id"] == "processing-annealing":
        field_names = list(ANNEALING_LABELS)
    elif prompt["id"] in ["processing-forging", "processing-hot-rolling"]:
        field_names = list(FORGING_LABELS)
    client = DeepSeekClient()
    if client.config.model == "deepseek-v4-pro":
        fail("当前 DeepSeek 模型不支持此图片识别，请在凭据配置中选择 deepseek-flash 后重试。原图已保存。")
    content = [{"type": "text", "text": prompt["input_prefix"] + json.dumps(capture.context.get("requirements", {}), ensure_ascii=False, sort_keys=True)}]
    try:
        for index, photo in enumerate([capture.photo, *[item.file for item in capture.extra_images.all()]], 1):
            with photo.open("rb") as stream:
                blob = stream.read()
            suffix = photo.name.rsplit(".", 1)[-1]
            mime = "jpeg" if suffix == "jpg" else suffix
            content.extend([{"type": "text", "text": f"照片{index}"},
                            {"type": "image_url", "image_url": {"url": f"data:image/{mime};base64,{base64.b64encode(blob).decode()}", "detail": "high"}}])
    except OSError:
        fail("图片原文件丢失，请重新上传。")
    try:
        result = client.chat([
            {"role": "system", "content": prompt["system"]},
            {"role": "user", "content": content},
        ], max_tokens=4000, thinking=False, timeout=(15, 120))
    except DeepSeekError:
        # 不把上游错误原文带回页面，避免网关回显凭据或请求体。
        OutsourcingCapture.objects.filter(pk=capture.pk, archived_at__isnull=True).update(recognition_status="failed")
        refresh_record(capture)
        fail("DeepSeek 识别失败，请检查凭据配置、模型与网络后重试。截图原图已保存。")
    try:
        raw = result["content"].strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1].rsplit("```", 1)[0]
        parsed = json.loads(raw)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("fields"), dict):
            raise ValueError
        quality = parsed.get("quality")
        if not isinstance(quality, dict) or not isinstance(quality.get("acceptable"), bool) or not isinstance(quality.get("issues", []), list) or any(not isinstance(item, str) for item in quality.get("issues", [])):
            raise ValueError
        quality = {"acceptable": quality["acceptable"], "issues": [item[:500] for item in quality.get("issues", [])[:20]], "retake_hint": str(quality.get("retake_hint", ""))[:500]}
        fields = {}
        for key in field_names:
            value = parsed["fields"].get(key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (str, int, float))):
                raise ValueError
            fields[key] = str(value)[:500] if value is not None else ""
        sources = parsed.get("sources", {})
        if not isinstance(sources, dict):
            raise ValueError
        warnings = parsed.get("warnings", [])
        channels = parsed.get("channels", [])
        uncertain = parsed.get("uncertain_fields", [])
        if any(not isinstance(items, list) or any(not isinstance(item, str) for item in items) for items in (warnings, channels, uncertain)):
            raise ValueError
        recognized = {"quality": quality, "fields": fields, "sources": {key: sources[key][:500] if isinstance(sources.get(key), str) else "" for key in field_names},
                      "warnings": [item[:500] for item in warnings[:20]], "channels": [item[:200] for item in channels[:20]],
                      "uncertain_fields": [key for key in uncertain if key in field_names],
                      "prompt_id": prompt["id"], "prompt_version": prompt["version"], "prompt_sha256": prompt["sha256"],
                      "model": result["model"], "recognized_at": timezone.now().isoformat()}
    except (ValueError, KeyError, TypeError, IndexError):
        OutsourcingCapture.objects.filter(pk=capture.pk, archived_at__isnull=True).update(recognition_status="failed")
        refresh_record(capture)
        fail("DeepSeek 返回的字段格式无效，请重试识别。截图原图已保存。")
    if capture.context.get("requires_review"):
        # 管理员看到的是待核对草稿，确认前不写正式工艺表或推进进度。
        OutsourcingCapture.objects.filter(pk=capture.pk, archived_at__isnull=True).update(
            recognized=recognized, recognition_status="review_pending")
        capture.refresh_from_db()
        return capture
    return refresh_record(archive(capture, recognized))


def archive(capture, recognized):
    """模型原值保留；异常只做标记，不要求工人补填，不伪造缺失值。"""
    if recognized.get("prompt_id") in ["processing-forging", "processing-hot-rolling", "processing-annealing"]:
        return archive_forging(capture, recognized)
    if capture.mode == "measurement":
        return archive_measurement(capture, recognized)
    fields = {key: "" if key in recognized.get("uncertain_fields", []) else value for key, value in recognized["fields"].items()}
    warnings = list(recognized.get("warnings", []))
    normalized = dict(fields)
    for key in TIME_FIELDS:
        value = fields.get(key, "")
        try:
            parsed = parse_datetime(value) if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}", value) else None
        except ValueError:
            parsed = None
        if not parsed:
            normalized[key] = ""
            warnings.append(f"{TIME_LABELS[key]}未识别到完整有效时间")
        else:
            if timezone.is_naive(parsed):
                parsed = timezone.make_aware(parsed)
            normalized[key] = timezone.localtime(parsed).isoformat(timespec="seconds")
            if parsed > timezone.now() + timedelta(minutes=5):
                warnings.append(f"{TIME_LABELS[key]}晚于当前时间")
    try:
        temperature = Decimal(fields.get("temperature", ""))
        if not temperature.is_finite() or not Decimal("-273.15") <= temperature <= 3000:
            raise ValueError
        normalized["temperature"] = str(temperature)
    except (InvalidOperation, ValueError):
        normalized["temperature"] = ""
        warnings.append("未识别到有效温度读数，已保留原图")
    if not fields.get("temperature_source"):
        warnings.append("温度读数来源不明")
    from .drawing import positive
    weight = positive(fields.get("weight_kg"))
    normalized["weight_kg"] = format(weight.normalize(), "f") if weight else ""
    if fields.get("material_text") and capture.ingot.code not in fields["material_text"]:
        warnings.append("截图材料/批号与扫码编号文字不同")
    issues = list(recognized.get("quality", {}).get("issues", []))
    if not normalized.get("query_start") or not normalized.get("temperature") or not normalized.get("temperature_source"):
        issues.append("缺少清晰的起始时间、温度或温度来源，请补拍软件完整画面")
    if normalized.get("query_start") and normalized.get("curve_start") and normalized["query_start"][:10] != normalized["curve_start"][:10]:
        warnings.append("查询起始日期与曲线起始日期不一致")
        issues.append("查询日期与曲线日期不一致，请上传同一加工批次的画面")
    if normalized.get("curve_start") and normalized.get("curve_end") and normalized["curve_end"] < normalized["curve_start"]:
        warnings.append("曲线结束时间早于开始时间")
        issues.append("曲线结束时间早于开始时间，请核对软件时间范围后重拍")
    recognized["warnings"] = list(dict.fromkeys(warnings))
    from .drawing import reject_capture
    if issues or recognized.get("quality", {}).get("acceptable") is False:
        return reject_capture(capture, recognized, issues)
    # 同时保存原始识别结果与规范化字段；并发重试不覆盖已归档结果。
    OutsourcingCapture.objects.filter(pk=capture.pk, archived_at__isnull=True).update(
        recognized=recognized, recognition_status="accepted", archived_data=normalized, archived_at=timezone.now(), archived_by="DeepSeek 自动识别")
    capture.refresh_from_db()
    return capture
