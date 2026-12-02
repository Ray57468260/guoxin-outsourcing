"""固定码上报审核：识别草稿与人工确认分离，确认后复用工序入账规则。"""
import hashlib
import json
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, F, Max, Min
from django.utils import timezone
from django.utils.datastructures import MultiValueDict
from rest_framework.exceptions import NotFound

from ..models import MaterialPhotoSubmission, OutsourcingIngot
from ..constants import PROCESSES
from ..processing import editing, recognition
from ..processing.drawing import DRAWING_LABELS
from ..processing.forging import field_labels, refresh_record
from ..processing.passes import sequence_for_pass
from ..reports.payloads import capture_photos
from ..validation import fail
from .materials import current_selection
from ..processing import lots


def group(pk):
    anchor = MaterialPhotoSubmission.objects.select_related("ingot__order").filter(pk=pk).first()
    if not anchor:
        raise NotFound("上报记录不存在。")
    query = MaterialPhotoSubmission.objects.filter(ingot=anchor.ingot, process=anchor.process, process_pass=anchor.process_pass)
    query = query.filter(upload_group=anchor.upload_group)
    items = list(query.select_related("capture").prefetch_related("capture__extra_images").order_by("created_at", "pk"))
    sequence = sequence_for_pass(anchor.ingot.order.steps, anchor.process, anchor.process_pass)
    return anchor, items, sequence


def detail(pk):
    anchor, items, sequence = group(pk)
    state = editing.get_detail(anchor.ingot_id, sequence)
    labels = field_labels(anchor.process) if anchor.process in ["forging", "hot-rolling", "annealing"] else DRAWING_LABELS
    values, photos, warnings, conflicts = {}, [], [], set()
    for item in items:
        capture = item.capture
        recognized = capture.recognized or {}
        for key, value in recognized.get("fields", {}).items():
            if key in labels and value not in (None, ""):
                if key in values and values[key] != str(value):
                    warnings.append(f"{labels[key]}在多张照片中不一致，请核对原图。")
                    conflicts.add(key)
                values[key] = str(value)
                if anchor.upload_group and (key in recognized.get("uncertain_fields", []) or
                        (key == "quantity" and not recognized.get("sources", {}).get("quantity"))):
                    conflicts.add(key)
        warnings.extend(recognized.get("warnings", []))
        warnings.extend(recognized.get("quality", {}).get("issues", []))
        warnings.extend(f"{labels.get(key, key)}识别不确定，请人工核对。" for key in recognized.get("uncertain_fields", []))
        if recognized.get("quality", {}).get("retake_hint"):
            warnings.append(recognized["quality"]["retake_hint"])
        photos.append({"capture_id": str(capture.pk), "urls": list(capture_photos(capture).values()),
            "status": capture.recognition_status, "fields": recognized.get("fields", {}),
            "rows": [{"label": labels.get(key, key), "value": value} for key, value in recognized.get("fields", {}).items() if value],
            "recognized": bool(recognized)})
    confirmed = all(item.capture.context.get("review_confirmed_at") for item in items)
    if anchor.upload_group:
        for key in conflicts:
            values[key] = ""
        if confirmed:
            values.update(items[0].capture.context.get("review_values", {}))
            lot = anchor.ingot.processing_lots.get(upload_group=anchor.upload_group)
            values["weight_kg"] = str(lot.output_weight) if lot.output_weight is not None else ""
            values["processed_at"] = timezone.localtime(lot.performed_at).isoformat()
    if state["record"] and not anchor.upload_group:
        values.update(state["values"])
        values["weight_kg"] = str(state["record"]["output_weight"]) if state["record"]["output_weight"] is not None else ""
        values["processed_at"] = state["record"]["performed_at"]
    weight = values.get("weight_kg", "")
    if not weight and values.get("weight_basis") == "net":
        try:
            factor = {"kg": Decimal(1), "t": Decimal(1000), "g": Decimal("0.001")}.get(values.get("weight_unit", "").lower())
            value = Decimal(values.get("weight_reading", ""))
            if factor and value.is_finite() and value > 0:
                weight = format(value * factor, "f")
        except InvalidOperation:
            pass
    previous = anchor.ingot.records.filter(sequence=sequence - 1).first()
    incoming = previous.output_weight if previous else anchor.ingot.initial_weight if sequence == 1 else None
    batch_progress = lots.progress(anchor.ingot, sequence) if anchor.upload_group else None
    revision = hashlib.sha256(json.dumps({"detail": state["revision"], "photos": photos, "batch_progress": batch_progress}, sort_keys=True).encode()).hexdigest()
    is_current_step = sequence == anchor.ingot.completed_steps + 1
    pending_count = sum(not photo["recognized"] for photo in photos)
    block_reason = ""
    if not confirmed:
        if anchor.ingot.completed_steps >= len(anchor.ingot.order.steps):
            block_reason = f"该材料已完成全部 {len(anchor.ingot.order.steps)} 道工序。本次上报属于第 {sequence} 道工序，可点击「编辑加工资料」修改保存。"
        elif not is_current_step:
            current = anchor.ingot.completed_steps + 1
            label = PROCESSES.get(anchor.ingot.order.steps[current - 1], "")
            block_reason = f"本次上报属于第 {sequence} 道工序，材料当前待报为第 {current} 道工序（{label}）。可点击「编辑加工资料」修改保存；补录完工须按工序顺序进行。"
        elif pending_count:
            block_reason = f"还有 {pending_count} 张照片未完成 AI 识别，请先点击「AI 看图识别」，再核对并确认。"
        if anchor.upload_group and len(items) != anchor.photo_count:
            block_reason = f"本次照片尚未传齐（{len(items)}/{anchor.photo_count}），请完成原提交的重试。"
    return {"id": anchor.pk, "material_code": anchor.ingot.code, "order_code": anchor.ingot.order.code,
        "ingot_id": str(anchor.ingot_id), "sequence": sequence,
        "actual_completed": state["actual_completed"],
        "label": state["label"], "factory": items[0].capture.context.get("factory", ""),
        "photos": photos, "fields": [{"key": key, "label": label, "value": values.get(key, "")} for key, label in labels.items()
            if key not in ["weight_kg", "measured_at", "processed_at"]],
        "warnings": list(dict.fromkeys(warnings)), "revision": revision, "confirmed": confirmed,
        "is_current_step": is_current_step, "confirm_block_reason": block_reason,
        "can_confirm": not confirmed and not block_reason and is_current_step and not pending_count,
        "upload_group": str(anchor.upload_group) if anchor.upload_group else None, "batch_progress": batch_progress,
        "target_quantity": batch_progress["target_quantity"] if batch_progress else None,
        "input_weight": "" if anchor.upload_group else str(incoming) if incoming is not None else "", "output_weight": weight,
        "performed_at": values.get("processed_at") or values.get("measured_at", "")}


def queue(page=1):
    try:
        page = int(page)
        if not 1 <= page <= 100000:
            raise ValueError
    except (ValueError, TypeError):
        fail("页码无效。")
    groups = MaterialPhotoSubmission.objects.values("ingot_id", "process", "process_pass", "upload_group").annotate(
        id=Min("pk"), latest=Max("created_at"), photo_count=Count("pk")).order_by("-latest", "id")
    total = groups.count()
    results = []
    for row in groups[(page - 1) * 20:page * 20]:
        anchor, items, sequence = group(row["id"])
        confirmed = all(item.capture.context.get("review_confirmed_at") for item in items)
        results.append({"id": row["id"], "material_code": anchor.ingot.code, "order_code": anchor.ingot.order.code,
            "upload_group": str(anchor.upload_group) if anchor.upload_group else None,
            "label": f"第{sequence}道 · {PROCESSES.get(anchor.process, anchor.process)}", "photo_count": row["photo_count"], "created_at": row["latest"].isoformat(),
            "status": "已确认" if confirmed else "待审核" if sequence == anchor.ingot.completed_steps + 1 else "进度已变化"})
    return {"results": results, "page": page, "has_more": page * 20 < total}


def recognize(pk, data):
    anchor, items, _ = group(pk)
    if anchor.upload_group and len(items) != anchor.photo_count:
        fail("本次上报照片尚未传齐，不能识别或入账。")
    current_selection(anchor.ingot, anchor.process, anchor.process_pass)
    scan = recognition.scan({"ingot_id": str(anchor.ingot_id), "process": anchor.process, "process_pass": anchor.process_pass})
    if data.get("capture_id"):
        items = [item for item in items if str(item.capture_id) == str(data["capture_id"])]
        if not items:
            fail("照片不属于本次上报工序。")
    for item in items:
        recognition.recognize(item.capture_id, {"scan_token": scan["token"]})
    return detail(pk)


@transaction.atomic
def confirm(pk, data, user):
    if data.get("confirm") is not True:
        fail("请核对原图与表格内容后确认。")
    if not isinstance(data.get("revision"), str) or not data["revision"]:
        fail("缺少审核版本，请刷新后重新核对。")
    anchor, items, sequence = group(pk)
    # 与匿名上传竞争同一材料行的写锁；重新读取照片和版本后再核对审核快照。
    OutsourcingIngot.objects.filter(pk=anchor.ingot_id).update(version=F("version"))
    anchor, items, sequence = group(pk)
    if all(item.capture.context.get("review_revision") == data.get("revision") for item in items):
        return detail(pk)
    snapshot = detail(pk)
    if not snapshot["can_confirm"]:
        fail(snapshot["confirm_block_reason"] or "该上报已确认，请刷新后查看。")
    if data.get("revision") != snapshot["revision"]:
        fail("照片、识别结果或工序已变化，请刷新并重新核对。")
    scope, factory = current_selection(anchor.ingot, anchor.process, anchor.process_pass)
    if any(item.capture.context.get("factory") != scope["factory"] for item in items):
        fail("上报加工厂与当前分派不一致，请先核对加工资料。")
    values = data.get("values")
    keys = {field["key"] for field in snapshot["fields"]}
    if not isinstance(values, dict) or set(values) != keys:
        fail("请完整核对表格字段后提交。")
    if anchor.upload_group:
        lots.confirm_lot(anchor, items, sequence, data, user, factory)
    else:
        state = editing.get_detail(anchor.ingot_id, sequence)
        editing.save_detail(anchor.ingot_id, sequence, {"revision": state["revision"], "factory": str(factory),
            "actual_completed": True, "values": values, "input_weight": snapshot["input_weight"],
            "output_weight": data.get("output_weight"), "performed_at": data.get("performed_at"),
            "operator": user.get_username(), "note": "小程序上报经管理员核对确认"}, MultiValueDict())
    for item in items:
        capture = item.capture
        capture.refresh_from_db()
        capture.context.update(review_confirmed_at=timezone.now().isoformat(), review_confirmed_by=user.pk,
            review_revision=data["revision"], review_values=values)
        # 原图作为已核对证据归档；最终表格数值只保存在人工核对主记录中。
        capture.archived_at = capture.archived_at or timezone.now()
        capture.archived_by = "管理员人工核对"
        capture.recognition_status = "accepted"
        capture.save(update_fields=["context", "archived_at", "archived_by", "recognition_status"])
    refresh_record(items[0].capture)
    return detail(pk)
