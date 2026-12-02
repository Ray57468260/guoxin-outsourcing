"""加工记录与材料的接口展示数据。"""
from django.utils import timezone

from ..constants import PHOTO_KINDS, PROCESSES
from ..orders.production import (
    operation_payload,
    production_link,
    qr_payload,
    step_labels,
)
from .weights import number, percent, weight_difference


def capture_photos(capture, include_hidden=False):
    photos = {}
    for kind in (["watermark"] if capture.photo else PHOTO_KINDS):
        field = capture.photo if kind == "watermark" else getattr(capture, f"{kind}_photo")
        if field:
            photos[kind] = f"/api/outsourcing/captures/{capture.pk}/photos/{kind}/"
    photos.update({str(item.pk): f"/api/outsourcing/capture-images/{item.pk}/" for item in capture.extra_images.all()})
    hidden = capture.context.get("hidden_photo_keys", [])
    return photos if include_hidden else {key: url for key, url in photos.items() if key not in hidden}


def capture_payload(capture):
    from ..processing.passes import pass_payload

    return {
        "id": str(capture.pk),
        "mode": capture.mode,
        "version": capture.version,
        "session_id": str(capture.session_id) if capture.session_id else None,
        "processing": pass_payload(capture.process, capture.process_pass) if capture.process else None,
        "recognition_status": "accepted" if capture.archived_at else capture.recognition_status,
        "uploaded_at": capture.created_at.isoformat(),
        "recognized": capture.recognized,
        "context": {key: value for key, value in capture.context.items() if key != "manual_edits"},
        "archived_data": capture.archived_data,
        "archived_at": capture.archived_at.isoformat() if capture.archived_at else None,
        "archived_by": capture.archived_by,
        **production_link(capture.ingot.order),
        "operation": operation_payload(capture.operation) if capture.operation_id else None,
        "photos": capture_photos(capture),
    }


def record_payload(record):
    loss = weight_difference(record.input_weight, record.output_weight)
    performed_at = record.performed_at.isoformat()
    if record.capture_id:
        photos = capture_photos(record.capture)
        source = "document" if record.capture.context.get("source_document") else record.capture.mode
        if source == "document":
            performed_at = timezone.localdate(record.performed_at).isoformat()
    elif record.ingot.order.is_demo:
        photos = {"watermark": f"/api/outsourcing/demo-photos/{record.ingot_id}/{record.sequence}/watermark/"}
        source = "demo"
    else:
        photos = {}
        source = "manual"
    return {
        "id": str(record.pk),
        "ingot_id": str(record.ingot_id),
        "sequence": record.sequence,
        "operation": operation_payload(record.operation) if record.operation_id else None,
        "process": record.process,
        "process_label": PROCESSES[record.process],
        "factory": record.factory,
        "input_weight": number(record.input_weight),
        "output_weight": number(record.output_weight),
        "loss": number(loss),
        "loss_rate": percent(loss, record.input_weight),
        "operator": record.operator,
        "note": record.note,
        "performed_at": performed_at,
        "source": source,
        "photos": photos,
        "actual_values": record.capture.archived_data if record.capture_id else {},
        "uploaded_at": record.capture.created_at.isoformat() if record.capture_id else record.created_at.isoformat(),
    }


def processing_dates(records):
    """只汇总实际加工记录，不用上传时间或交期补齐缺失日期。"""
    dates = sorted({timezone.localdate(record.performed_at).isoformat() for record in records})
    return {
        "processing_dates": dates,
        "processing_started_on": dates[0] if dates else None,
        "last_processed_on": dates[-1] if dates else None,
    }


def report_summaries(records):
    return [
        {
            "process_pass": record.process_pass,
            "status": record.data.get("status"),
            "missing_fields": record.data.get("missing_fields", []),
            "updated_at": record.updated_at.isoformat(),
        }
        for record in records
    ]


def process_route(ingot):
    """工作台与小程序共用订单路线、实际记录；照片上报只关联道次，不定义流程。"""
    records = {record.sequence: record for record in ingot.records.all()}
    assignments = {item.sequence: item.factory for item in ingot.order.process_factories.all()}
    submissions = {}
    for item in ingot.public_photo_submissions.all():
        if item.capture.context.get("review_confirmed_at"):
            continue
        key = (item.process, item.process_pass)
        submissions[key] = min(submissions.get(key, item.pk), item.pk)
    captures = list(ingot.captures.all())
    counts, route = {}, []
    for sequence, process in enumerate(ingot.order.steps, 1):
        counts[process] = counts.get(process, 0) + 1
        occurrence = counts[process]
        record = records.get(sequence)
        factory = assignments.get(sequence) or (record.factory if record else None)
        current = sequence == ingot.completed_steps + 1
        review_id = submissions.get((process, occurrence))
        photos = [capture for capture in captures if (capture.process == process and capture.process_pass == occurrence)
                  or (record and capture.pk == record.capture_id)]
        route.append({"sequence": sequence, "process": process, "process_pass": occurrence,
            "label": f"第{sequence}道 · {PROCESSES[process]}",
            "factory": factory if factory else "未分派",
            "status": "已完成" if sequence <= ingot.completed_steps else "待审核" if current and review_id else "待上报" if current else "未开始",
            "actual_completed": bool(record), "is_current_step": current, "review_id": review_id,
            "photo_count": sum(len(capture_photos(capture)) for capture in photos),
            "performed_at": timezone.localdate(record.performed_at).isoformat() if record else "",
            "input_weight": number(record.input_weight) if record else "",
            "output_weight": number(record.output_weight) if record else ""})
        from ..processing.lots import progress
        route[-1]["batch_progress"] = progress(ingot, sequence)
    return route


def ingot_payload(ingot):
    from ..processing.lots import batch_rows
    records = list(ingot.records.all())
    reports = list(ingot.process_reports.all())
    steps = step_labels(ingot.order.steps)
    done = ingot.completed_steps >= len(steps)
    production = ingot.order.production_order
    operations = []
    if production:
        operations = [operation_payload(operation) for operation in production.operations.all()]

    if done:
        status = "completed"
        next_label = "加工完成 · 待移交质检"
        if production and production.quality_file:
            next_label = "加工完成 · 质量文件已归档"
    else:
        status = "processing" if records or ingot.processing_lots.all() else "waiting"
        next_label = steps[ingot.completed_steps]

    return {
        "id": str(ingot.pk),
        "code": ingot.code,
        "order_id": str(ingot.order_id),
        "order_code": ingot.order.code,
        **production_link(ingot.order),
        **processing_dates([*records, *ingot.processing_lots.all()]),
        "due_date": ingot.order.due_date.isoformat() if ingot.order.due_date else None,
        "operations": operations,
        "product": ingot.order.product,
        "material": ingot.order.material,
        "furnace": ingot.furnace,
        "produced_date": str(ingot.produced_date) if ingot.produced_date else None,
        "factory": ingot.factory,
        "initial_weight": number(ingot.initial_weight),
        "current_weight": number(ingot.current_weight),
        "loss": number(weight_difference(ingot.initial_weight, ingot.current_weight)),
        "version": ingot.version,
        "completed_steps": ingot.completed_steps,
        "steps": ingot.order.steps,
        "step_labels": steps,
        "process_route": process_route(ingot),
        "status": status,
        "next_process": None if done else ingot.order.steps[ingot.completed_steps],
        "next_label": next_label,
        "records": [record_payload(record) for record in records],
        "processing_batches": [dict(row, sequence=sequence) for sequence in range(1, len(steps) + 1) for row in batch_rows(ingot, sequence)],
        "qr_payload": qr_payload(ingot),
        "pending_photos": [capture_payload(capture) for capture in ingot.pending_captures],
        "forging_reports": report_summaries((report for report in reports if report.process == "forging")),
        "hot_rolling_reports": report_summaries((report for report in reports if report.process == "hot-rolling")),
        "solution_treatment_reports": report_summaries((report for report in reports if report.process == "annealing")),
        "drawing_reports": report_summaries((report for report in reports if report.process == "cold-drawing")),
        "is_demo": ingot.order.is_demo,
        "assignments": ingot.assignments,
    }
