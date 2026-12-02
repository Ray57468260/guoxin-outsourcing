"""加工明细人工核对：修改实际记录，图片可移除和恢复，保留原件与修改前值。"""
import hashlib
import json
import uuid
from copy import deepcopy
from datetime import datetime, time
from decimal import Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q, F
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.outsourcing.models import (
    ProcessTrackingRecord, OutsourcingCapture, OutsourcingCaptureImage,
    OutsourcingIngot, OutsourcingProcessFactory, OutsourcingRecord, ProductionOperation,
)
from .drawing import actual_spec
from .forging import refresh_record
from ..orders.entry import text
from ..photos.captures import validate_photo
from ..constants import PROCESSES
from ..orders.factories import process_factory, factory_name
from ..reports.payloads import capture_photos, record_payload, process_route
from ..reports.fields import editable_fields
from ..validation import fail, identifier, ingot_object
from .passes import pass_number


def context(ingot_id, sequence):
    ingot = ingot_object(ingot_id)
    sequence = pass_number(sequence)
    if sequence > len(ingot.order.steps):
        fail("该工序不在材料的委外路线中。")
    process = ingot.order.steps[sequence - 1]
    number = ingot.order.steps[:sequence].count(process)
    operation = ProductionOperation.objects.filter(production_order_id=ingot.order.production_order_id, sequence=sequence).first() if ingot.order.production_order_id else None
    if ingot.order.production_order_id and (not operation or operation.process != process):
        fail("生产订单与委外批次路线不一致，请先核对工序。")
    record = ingot.records.filter(sequence=sequence).select_related("capture").first()
    captures = ingot.captures.filter(Q(operation__sequence=sequence) | Q(process=process, process_pass=number))
    if record and record.capture_id:
        captures = ingot.captures.filter(Q(pk__in=captures.values("pk")) | Q(pk=record.capture_id))
    captures = list(captures.select_related("operation").prefetch_related("extra_images").order_by("created_at", "pk"))
    report = ProcessTrackingRecord.objects.filter(ingot=ingot, process=process, process_pass=number).first()
    return ingot, sequence, process, number, operation, record, captures, report


def payload(state):
    ingot, sequence, process, number, operation, record, captures, report = state
    assignment = OutsourcingProcessFactory.objects.filter(order=ingot.order, sequence=sequence).first()
    labels, values = editable_fields(process, captures, report.data if report else {})
    photos = []
    for capture in captures:
        for key, url in capture_photos(capture, include_hidden=True).items():
            photos.append({"id": f"{capture.pk}:{key}", "url": url, "removed": key in capture.context.get("hidden_photo_keys", []),
                           "label": "质量文件原页" if capture.context.get("source_document") else "过程照片"})
    data = {
        "ingot_id": str(ingot.pk), "material_code": ingot.code, "order_code": ingot.order.code,
        "sequence": sequence, "process": process, "process_pass": number, "label": f"第{sequence}道 · {PROCESSES[process]}",
        "factory": assignment.factory if assignment else record.factory if record else "未分派",
        "route": process_route(ingot),
        "actual_completed": bool(record), "record": record_payload(record) if record else None,
        "values": values, "field_labels": labels, "photos": photos,
    }
    revision_data = {"ingot_version": ingot.version, "data": data,
        "captures": [{"id": str(item.pk), "context": item.context, "data": item.archived_data, "status": item.recognition_status} for item in captures]}
    data["revision"] = hashlib.sha256(json.dumps(revision_data, sort_keys=True, default=str).encode()).hexdigest()
    previous = ingot.records.filter(sequence=sequence - 1).first()
    expected = previous.output_weight if previous else ingot.initial_weight if sequence == 1 else None
    data["expected_input_weight"] = str(expected) if expected is not None else ""
    return data


def get_detail(ingot_id, sequence):
    return payload(context(ingot_id, sequence))


def optional_weight(value):
    if value in (None, ""):
        return None
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result < 0 or result >= Decimal("1000000000") or result != result.quantize(Decimal(".001")):
            raise ValueError
        return result
    except (InvalidOperation, ValueError, TypeError):
        fail("重量须为非负数，最多三位小数，单位为kg；未记录时留空。")


def performed_time(value):
    try:
        stamp = parse_datetime(value) if isinstance(value, str) else None
        if not stamp:
            day = parse_date(value) if isinstance(value, str) else None
            stamp = datetime.combine(day, time.min) if day else None
        if not stamp:
            raise ValueError
        stamp = timezone.make_aware(stamp) if timezone.is_naive(stamp) else stamp
        if stamp > timezone.now():
            fail("实际加工时间不能晚于当前时间。")
        return stamp
    except (ValueError, TypeError):
        fail("请填写有效的实际加工时间。")


def protect_manual_report(report, values, factory, stamp):
    if not report:
        return
    data = deepcopy(report.data)
    verified = data.get("verified_data") or {
        "values": deepcopy(data.get("values", {})) if data.get("source_document") else {}, "fields": {},
        "sources": deepcopy(data.get("sources", {})), "source_document": data.get("source_document"),
    }
    verified.setdefault("values", {}).update(values)
    fields = {"factory": factory, "processing_date": timezone.localtime(stamp).date().isoformat()}
    verified.setdefault("fields", {}).update(fields)
    manual_fields = set(verified.get("manual_fields", []))
    manual_fields.update(f"values.{key}" for key in values)
    manual_fields.update(fields)
    verified["manual_fields"] = sorted(manual_fields)
    for key in values:
        verified.setdefault("sources", {})[key] = [{"evidence": "加工明细人工核对修改", "time": timezone.now().isoformat()}]
    if any(key in values and values[key] != data.get("values", {}).get(key) for key in ["section_shape", "diameter_mm", "width_mm", "thickness_mm"]):
        for key in ["after_spec", "deformation_percent", "deformation_basis"]:
            verified["fields"].pop(key, None)
    data["verified_data"] = verified
    report.data = data
    report.save(update_fields=["data", "updated_at"])


def save_detail(ingot_id, sequence, data, files):
    uploaded = files.getlist("photos")
    if len(uploaded) > 8 or sum(item.size for item in uploaded) > 30 * 1024 * 1024:
        fail("每次最多补充8张图片，总大小不超过30MB。")
    blobs = [validate_photo(item) for item in uploaded]
    saved_files = []
    try:
        with transaction.atomic():
            state = context(ingot_id, sequence)
            ingot, sequence, process, number, operation, record, captures, report = state
            had_report = report is not None
            before = payload(state)
            for key, expected in {"process": process, "sequence": sequence, "process_pass": number,
                                  "steps": ingot.order.steps}.items():
                if key in data and data[key] != expected:
                    fail("工序路线和道次由订单确定，不能在加工编辑中变更。")
            if data.get("revision") != before["revision"]:
                fail("加工记录或照片已被更新，请重新打开编辑后重试。")
            factory = factory_name(data.get("factory"))
            if factory != before["factory"]:
                fail("加工厂由订单工序分派确定，加工编辑只能查看，不能变更。")
            removed = data.get("removed_photo_ids", [])
            photo_ids = {photo["id"] for photo in before["photos"]}
            if not isinstance(removed, list) or any(not isinstance(item, str) or item not in photo_ids for item in removed):
                fail("图片不属于当前材料和工序，请刷新后重试。")
            actual = data.get("actual_completed") is True
            if record and not actual:
                fail("已有实际加工记录，不能通过编辑撤销工序完工。")
            values = data.get("values", {}) if actual else {}
            if not isinstance(values, dict) or len(values) > 100:
                fail("工艺数值格式无效。")
            for key, value in values.items():
                if key not in before["values"] or not isinstance(value, (str, int, float, type(None))) or len(str(value)) > 1000:
                    fail("工艺数值字段无效，请刷新后重试。")
            values = {key: "" if value is None else str(value).strip() for key, value in values.items()}
            for key, value in values.items():
                numeric = (key.endswith("_mm") and key != "product_spec_mm") or key.endswith("_c") or key in ["hold_minutes", "quantity", "weight_reading"]
                if numeric and value:
                    try:
                        number_value = Decimal(value)
                        if not number_value.is_finite() or number_value < 0:
                            raise ValueError
                    except (InvalidOperation, ValueError):
                        fail(f"{before['field_labels'].get(key, key)}须填写非负数值，不含单位。")
            if values.get("section_shape", "") not in ["", "round", "rectangle"]:
                fail("请选择圆形或矩形截面，未记录时留空。")
            if OutsourcingIngot.objects.filter(pk=ingot.pk, version=ingot.version).update(version=F("version") + 1) != 1:
                fail("材料已被更新，请刷新后重试。")
            ingot.version += 1
            for capture in captures:
                hidden = [photo_id.split(":", 1)[1] for photo_id in removed if photo_id.startswith(str(capture.pk) + ":")]
                capture.context["hidden_photo_keys"] = hidden
                capture.context.setdefault("manual_edits", []).append({"time": timezone.now().isoformat(), "before": before})
                capture.save(update_fields=["context"])
            main = record.capture if record and record.capture_id else None
            if main:
                main = next((item for item in captures if item.pk == main.pk), main)
            if not main and (actual or blobs):
                main = OutsourcingCapture.objects.create(ingot=ingot, operation=operation, process=process, process_pass=number,
                    version=ingot.version, mode="screenshot" if process in ["forging", "hot-rolling", "annealing"] else "measurement",
                    fingerprint=uuid.uuid4().hex, recognition_status="manual_saved",
                    context={"factory": str(factory), "furnace": ingot.furnace,
                             "requirements": operation.requirements if operation else {}, "manual_upload": True,
                             "manual_edits": [{"time": timezone.now().isoformat(), "before": before}]})
                captures.append(main)
            if actual:
                if ingot.processing_lots.filter(sequence=sequence).exists():
                    fail("该工序已按加工批次入账，请查看各批加工记录，不能覆盖整道工序的汇总值。")
                stamp = performed_time(data.get("performed_at"))
                if ingot.produced_date and timezone.localdate(stamp) < ingot.produced_date:
                    fail("加工日期不能早于材料生产日期。")
                incoming = optional_weight(data.get("input_weight"))
                output = optional_weight(data.get("output_weight"))
                if incoming is not None and output is not None and output > incoming:
                    fail("产出重量不能大于本工序投入重量。")
                previous = ingot.records.filter(sequence=sequence - 1).first()
                expected = previous.output_weight if previous else ingot.initial_weight if sequence == 1 else None
                if expected is not None and incoming != expected:
                    fail("本工序投入须与前道产出（首道为已登记出厂重量）一致，请先核对前道重量。")
                if not record and (sequence != ingot.completed_steps + 1 or output is None):
                    fail("补录实际加工须按路线顺序进行，并填写本次产出重量。")
                following = ingot.records.filter(sequence=sequence + 1).first()
                if following and output != (record.output_weight if record else None):
                    if following.output_weight is not None and output is not None and following.output_weight > output:
                        fail("修改后的产出小于下一道已记录的产出，请先核对后续重量。")
                    following.input_weight = output
                    following.save(update_fields=["input_weight"])
                if sequence == ingot.completed_steps and record and record.output_weight is not None and output is None:
                    fail("最新工序的已知产出不能清空，请填写核对后的实际重量。")
                operator = text(data, "operator", "操作人", 80, required=False)
                note = text(data, "note", "记录备注", 500, required=False)
                record, _ = OutsourcingRecord.objects.update_or_create(ingot=ingot, sequence=sequence, defaults={
                    "operation": operation, "process": process, "factory": factory, "capture": main,
                    "input_weight": incoming, "output_weight": output, "operator": operator, "note": note,
                    "performed_at": stamp, **({"request_id": uuid.uuid4()} if not record else {}),
                })
                if sequence >= ingot.completed_steps and output is not None:
                    ingot.current_weight = output
                    ingot.completed_steps = max(ingot.completed_steps, sequence)
                    ingot.factory = process_factory(ingot, ingot.completed_steps + 1, factory) if ingot.completed_steps < len(ingot.order.steps) else factory
                    ingot.save(update_fields=["current_weight", "completed_steps", "factory"])
                fields = {**values, "weight_kg": str(output) if output is not None else "", "processed_at": timezone.localdate(stamp).isoformat()}
                section = actual_spec(fields)
                if process in ["forging", "hot-rolling"] and section and not fields.get("product_spec_mm"):
                    fields["product_spec_mm"] = section["text"]
                main.archived_data = {**main.archived_data, **fields}
                main.archived_at = main.archived_at or timezone.now()
                main.archived_by = "加工明细人工核对"
                main.recognition_status = "accepted"
                main.context.update({"factory": str(factory)})
                main.save(update_fields=["archived_data", "archived_at", "archived_by", "recognition_status", "context"])
                if not report and process in ["forging", "hot-rolling", "annealing", "cold-drawing"]:
                    refresh_record(main)
                    report = context(ingot_id, sequence)[-1]
                edited_fields = {key: value for key, value in fields.items() if str(report.data.get("values", {}).get(key) or "") != str(value)} if had_report else fields
                protect_manual_report(report, edited_fields, factory, stamp)
            if blobs:
                # 新补图作为独立原图证据保存，不能冒充原始质量文件页或已识别图片。
                if main.photo or any(getattr(main, f"{kind}_photo") for kind in ["plate", "process", "weight"]):
                    main = OutsourcingCapture.objects.create(ingot=ingot, operation=operation, process=process, process_pass=number,
                        version=ingot.version, mode="screenshot" if process in ["forging", "hot-rolling", "annealing"] else "measurement",
                        fingerprint=uuid.uuid4().hex, recognition_status="manual_saved",
                        context={"factory": str(factory), "furnace": ingot.furnace,
                                 "requirements": operation.requirements if operation else {}, "manual_upload": True})
                    captures.append(main)
                for index, (blob, extension) in enumerate(blobs, 1):
                    if not main.photo and not any(getattr(main, f"{kind}_photo") for kind in ["plate", "process", "weight"]):
                        main.photo.save(f"manual.{extension}", ContentFile(blob), save=False)
                        saved_files.append(main.photo)
                        main.save(update_fields=["photo"])
                    else:
                        image = OutsourcingCaptureImage(capture=main, position=index)
                        image.file.save(f"manual.{extension}", ContentFile(blob), save=False)
                        saved_files.append(image.file)
                        image.save()
            for capture in captures:
                refresh_record(capture)
        return get_detail(ingot_id, sequence)
    except Exception:
        for field in saved_files:
            field.delete(save=False)
        raise
