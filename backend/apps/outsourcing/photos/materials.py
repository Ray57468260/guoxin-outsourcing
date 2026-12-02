"""每件原材料的固定上传码，以及按当前工序分派校验的单张照片提交。"""
import base64
import fitz
import hashlib
import io
import os
import uuid
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

import qrcode
import qrcode.image.svg
from django.core import signing
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from ..models import OutsourcingIngot, MaterialPhotoSubmission, MaterialPiece
from ..processing import recognition as processing_screenshot
from ..constants import PROCESSES
from ..processing.passes import selection, sequence_for_pass, pass_number
from ..validation import fail, identifier, ingot_object

TICKET_SALT = "material-photo-selection"
DAILY_LIMIT = 80


def code_payload(ingot, *, token=None, label=None):
    """授权人员可重复取回同一明文能力码；业务列表不返回该字段。"""
    token = token or ingot.photo_code
    entry = os.environ.get("OUTSOURCING_UPLOAD_ENTRY_URL", "").strip()
    parsed = urlsplit(entry)
    valid_entry = parsed.scheme == "https" and bool(parsed.netloc) and not parsed.username and not parsed.fragment
    if valid_entry:
        query = [(key, value) for key, value in parse_qsl(parsed.query) if key != "token"]
        entry_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode([*query, ("token", token)]), ""))
    else:
        entry_url = "guoxin-photo:" + token
    buffer = io.BytesIO()
    qrcode.make(entry_url, image_factory=qrcode.image.svg.SvgPathImage).save(buffer)
    with fitz.open(stream=buffer.getvalue(), filetype="svg") as document:
        png = document[0].get_pixmap(matrix=fitz.Matrix(4, 4)).tobytes("png")
    return {"qr_png": "data:image/png;base64," + base64.b64encode(png).decode("ascii"), "material_code": label or ingot.code, "enabled": ingot.photo_upload_enabled,
            "token": token, "entry_url": entry_url, "qr_svg": buffer.getvalue().decode(),
            "wechat_ready": valid_entry and os.environ.get("OUTSOURCING_UPLOAD_WECHAT_RULE_READY") == "1"}


def find_material(token, *, require_upload_enabled=True):
    if not isinstance(token, str) or len(token) != 43:
        raise NotFound("材料二维码不存在，请联系平台人员核对。")
    ingot = OutsourcingIngot.objects.select_related("order__production_order").filter(photo_code=token).first()
    if not ingot:
        piece = MaterialPiece.objects.select_related("ingot__order__production_order").filter(photo_code=token).first()
        if piece:
            ingot = piece.ingot
            ingot.scanned_piece_code = piece.code
    if not ingot:
        raise NotFound("材料二维码不存在，请联系平台人员核对。")
    if require_upload_enabled and not ingot.photo_upload_enabled:
        raise PermissionDenied("该材料的照片提交已暂停，请联系平台人员。")
    return ingot


def current_selection(ingot, process, number):
    sequence = ingot.completed_steps + 1
    if sequence > len(ingot.order.steps):
        fail("该材料已完成全部工序，无需继续上报。")
    expected = ingot.order.steps[sequence - 1]
    if process != expected or number != ingot.order.steps[:sequence].count(expected):
        fail("当前工序已变化，请刷新材料信息后重新拍照上报。")
    operation, number = selection(ingot, process, number)
    sequence = sequence_for_pass(ingot.order.steps, process, number)
    assignment = ingot.order.process_factories.filter(sequence=sequence).first()
    if not assignment or not assignment.factory:
        fail("该工序尚未填写加工厂，请联系平台人员。")
    scope = {"ingot": str(ingot.pk), "order": str(ingot.order_id), "process": process, "number": number,
             "version": ingot.version,
             "sequence": sequence, "operation": str(operation.pk) if operation else "", "factory": str(assignment.factory)}
    return scope, assignment.factory


def public_summary(ingot):
    counts, choices = {}, []
    for sequence, process in enumerate(ingot.order.steps, 1):
        if process not in PROCESSES:
            continue
        counts[process] = counts.get(process, 0) + 1
        number = counts[process]
        if sequence != ingot.completed_steps + 1:
            continue
        choice = {"key": f"{process}:{number}", "process": process, "process_pass": number,
                  "label": f"{PROCESSES[process]} · 第{number}次", "factory": "", "available": False, "ticket": ""}
        try:
            scope, factory = current_selection(ingot, process, number)
            choice.update(factory=factory, available=True, ticket=signing.dumps(scope, salt=TICKET_SALT))
        except ValidationError:
            choice["unavailable_reason"] = "该工序未分派或路线待核对，请联系平台人员。"
        choices.append(choice)
    return {"material_code": ingot.code, **({"piece_code": ingot.scanned_piece_code} if hasattr(ingot, "scanned_piece_code") else {}), "choices": choices, "daily_limit": DAILY_LIMIT,
            "completed": ingot.completed_steps >= len(ingot.order.steps)}


def receipt(submission):
    return {"submission_id": str(submission.submission_id), "received": True,
            "received_at": submission.created_at.isoformat(), "detail": "照片已保存，等待管理员识别并确认。"}


def submit(token, data, files):
    saved_files = []
    validating = data.get("validate_only") == "true"
    committed = False
    try:
        with transaction.atomic():
            result = submit_atomic(token, data, files, saved_files)
            if validating:
                transaction.set_rollback(True)
        committed = not validating
        return result
    finally:
        if not committed:
            for field in saved_files:
                field.delete(save=False)


def submit_atomic(token, data, files, saved_files):
    ingot = find_material(token)
    if ingot.completed_steps >= len(ingot.order.steps):
        fail("该材料已完成全部工序，不能再上传照片。")
    if set(data.keys()) - {"submission_id", "photos", "process", "process_pass", "ticket", "validate_only", "validation_token", "upload_group", "photo_index", "photo_count"}:
        fail("材料二维码仅接受工序选择和照片，不能修改材料或加工厂。")
    if "validate_only" in data and data["validate_only"] != "true":
        fail("照片校验参数无效。")
    if set(files.keys()) != {"photos"} or len(files.getlist("photos")) != 1:
        fail("每次请提交一张照片。")
    uploaded = files["photos"]
    if uploaded.size > 10 * 1024 * 1024:
        fail("单张照片不能超过10MB。")
    submission_id = identifier(data.get("submission_id"))
    upload_group, photo_index, photo_count = None, None, None
    if data.get("upload_group"):
        upload_group = identifier(data["upload_group"])
        try:
            photo_index, photo_count = int(data["photo_index"]), int(data["photo_count"])
        except (KeyError, TypeError, ValueError):
            fail("本次上传的照片序号或总数无效。")
        if not 1 <= photo_index <= photo_count <= 8:
            fail("每次上报须为1至8张照片。")
        group = MaterialPhotoSubmission.objects.filter(upload_group=upload_group)
        if group.exclude(ingot=ingot, process=data.get("process"), process_pass=data.get("process_pass"), photo_count=photo_count).exists():
            fail("本次上报已绑定其他材料、工序或照片数量，请重新提交。")
        if group.filter(photo_index=photo_index).exclude(submission_id=submission_id).exists():
            fail("本次上报的照片序号已使用。")
    process, number = data.get("process"), pass_number(data.get("process_pass"))
    digest = hashlib.sha256(uploaded.read()).hexdigest()
    uploaded.seek(0)
    existing = MaterialPhotoSubmission.objects.filter(ingot=ingot, submission_id=submission_id).first()
    if existing:
        if (existing.upload_group, existing.photo_index, existing.photo_count) != (upload_group, photo_index, photo_count) or existing.sha256 != digest or existing.process != process or existing.process_pass != number:
            fail("该提交编号已用于其他照片或工序，请重新选择照片。")
        return receipt(existing)
    scope, factory = current_selection(ingot, process, number)
    try:
        ticket = signing.loads(str(data.get("ticket", "")), salt=TICKET_SALT, max_age=15 * 60)
    except signing.BadSignature:
        fail("工序选择已过期，请刷新工序信息后重试；材料二维码无需更换。")
    if ticket != scope:
        fail("工序或加工厂已变化，请刷新工序信息后重新确认；材料二维码无需更换。")
    # 写入后重新读取进度，防止与管理员确认同时发生时沿用旧工序。
    today = timezone.localdate()
    # 写入材料行以串行化同材料上传；配额按上海自然日恢复，不使固定码永久耗尽。
    updated = OutsourcingIngot.objects.filter(pk=ingot.pk, photo_upload_enabled=True, photo_upload_day=today,
        photo_upload_count__lt=DAILY_LIMIT).update(photo_upload_count=F("photo_upload_count") + 1)
    if not updated:
        updated = OutsourcingIngot.objects.filter(Q(photo_upload_day__isnull=True) | ~Q(photo_upload_day=today),
            pk=ingot.pk, photo_upload_enabled=True).update(photo_upload_day=today, photo_upload_count=1)
    if not updated:
        raise PermissionDenied("该材料今日提交已达80张或提交已暂停，请联系平台人员，次日配额自动恢复。")
    ingot.refresh_from_db()
    current_scope, factory = current_selection(ingot, process, number)
    if current_scope != scope:
        fail("工序或加工厂已变化，请刷新后重试。")
    scan = processing_screenshot.scan({"ingot_id": str(ingot.pk), "process": process, "process_pass": number})
    capture = processing_screenshot.upload({"scan_token": scan["token"], "factory": str(factory),
        "session_id": str(uuid.uuid4())}, files, requires_review=True)
    saved_files.append(capture.photo)
    saved_files.extend(image.file for image in capture.extra_images.all())
    if data.get("validate_only") == "true":
        return {"validated": True, "detail": "图片格式有效，提交后等待管理员审核。"}
    if upload_group:
        capture.context["upload_group"] = str(upload_group)
    if hasattr(ingot, "scanned_piece_code"):
        capture.context["scanned_piece_code"] = ingot.scanned_piece_code
    if upload_group or hasattr(ingot, "scanned_piece_code"):
        capture.save(update_fields=["context"])
    submission = MaterialPhotoSubmission.objects.create(ingot=ingot, submission_id=submission_id,
        upload_group=upload_group, photo_index=photo_index, photo_count=photo_count,
        sha256=digest, process=process, process_pass=number, capture=capture)
    return receipt(submission)
