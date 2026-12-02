"""批量加工入账与跟踪表共用数据源；一次提交是一批证据，不按照片累加数量。"""
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from ..models import ProcessingLot, MaterialPhotoSubmission, OutsourcingCapture, OutsourcingRecord
from ..reports.weights import number, total_weight
from ..validation import fail
from . import editing


def integer_quantity(value):
    try:
        result = Decimal(str(value))
        if isinstance(value, bool) or not result.is_finite() or result <= 0 or result > 1000000 or result != result.to_integral_value():
            raise ValueError
        return int(result)
    except (InvalidOperation, TypeError, ValueError):
        fail("请核对照片中的本次数量，填写正整数根数；无法识别时须人工核对，不能用计划量代填。")


def progress(ingot, sequence):
    lots = [lot for lot in ingot.processing_lots.all() if lot.sequence == sequence]
    operation = next((item for item in ingot.order.production_order.operations.all() if item.sequence == sequence), None) if ingot.order.production_order_id else None
    target = lots[0].target_quantity if lots else None
    if target is None and operation and operation.requirements.get("quantity_unit") in ["根", "支", "件"]:
        if operation.requirements.get("quantity"):
            target = integer_quantity(operation.requirements["quantity"])
    return {"completed_quantity": sum(lot.quantity for lot in lots), "target_quantity": target, "batch_count": len(lots)}


def common_values(lots):
    keys = set().union(*(lot.values.keys() for lot in lots)) if lots else set()
    values = {}
    for key in keys:
        candidates = {str(lot.values.get(key) or "") for lot in lots}
        values[key] = candidates.pop() if len(candidates) == 1 else ""
    values.update(quantity=str(sum(lot.quantity for lot in lots)), quantity_unit="根")
    weight = total_weight(lot.output_weight for lot in lots)
    values["weight_kg"] = number(weight) or ""
    return values


def confirm_lot(anchor, items, sequence, data, user, factory):
    existing = ProcessingLot.objects.filter(upload_group=anchor.upload_group).first()
    if existing:
        return
    values = data["values"]
    quantity = integer_quantity(values.get("quantity"))
    if values.get("quantity_unit") not in ["根", "支", "件"]:
        fail("本次加工数量单位须为根、支或件。")
    state = progress(anchor.ingot, sequence)
    target = state["target_quantity"] or integer_quantity(data.get("target_quantity"))
    if quantity + state["completed_quantity"] > target:
        fail(f"本次{quantity}根加已完成{state['completed_quantity']}根超过工序总量{target}根，请核对重复上报或数量。")
    hashes = set(item.sha256 for item in items)
    approved = ProcessingLot.objects.filter(ingot=anchor.ingot, sequence=sequence)
    for prior in approved:
        old = set(MaterialPhotoSubmission.objects.filter(upload_group=prior.upload_group).values_list("sha256", flat=True))
        if hashes == old:
            fail("本组照片与已入账加工批完全相同，不能重复累计数量。")
    # 复用字段与日期校验，但本批未完成整道工序时不调用整批完工接口。
    for key, value in values.items():
        if not isinstance(value, (str, int, float, type(None))) or isinstance(value, bool) or len(str(value)) > 1000:
            fail("工艺数值格式无效。")
        numeric = (key.endswith("_mm") and key != "product_spec_mm") or key.endswith("_c") or key in ["hold_minutes", "weight_reading"]
        if numeric and value not in (None, ""):
            try:
                number_value = Decimal(str(value))
                if not number_value.is_finite() or number_value < 0:
                    raise ValueError
            except (InvalidOperation, ValueError):
                fail("工艺数值须为非负数，不含单位。")
    values = {key: "" if value is None else str(value).strip() for key, value in values.items()}
    if values.get("section_shape", "") not in ["", "round", "rectangle"]:
        fail("请选择圆形或矩形截面。")
    stamp = editing.performed_time(data.get("performed_at"))
    if anchor.ingot.produced_date and timezone.localdate(stamp) < anchor.ingot.produced_date:
        fail("加工日期不能早于材料生产日期。")
    incoming, output = editing.optional_weight(data.get("input_weight")), editing.optional_weight(data.get("output_weight"))
    if incoming is not None and output is not None and output > incoming:
        fail("本批产出重量不能大于投入重量。")
    values.update(quantity=str(quantity), quantity_unit="根")
    ProcessingLot.objects.create(ingot=anchor.ingot, upload_group=anchor.upload_group, sequence=sequence,
        process=anchor.process, factory=factory, quantity=quantity, target_quantity=target, values=values,
        input_weight=incoming, output_weight=output, performed_at=stamp, confirmed_by=user, revision=data["revision"])
    lots = list(anchor.ingot.processing_lots.filter(sequence=sequence))
    if sum(lot.quantity for lot in lots) == target:
        if anchor.ingot.records.filter(sequence=sequence).exists():
            fail("该工序已有整批入账记录，请核对后再确认，不能重复入账。")
        combined = common_values(lots)
        output_total = total_weight(lot.output_weight for lot in lots)
        input_total = total_weight(lot.input_weight for lot in lots)
        previous = anchor.ingot.records.filter(sequence=sequence - 1).first()
        known_input = previous.output_weight if previous else anchor.ingot.initial_weight if sequence == 1 else None
        if input_total is not None and known_input is not None and input_total != known_input:
            fail("本工序各批投入合计与上道产出不一致，请核对批次重量。")
        if output_total is not None and known_input is not None and output_total > known_input:
            fail("本工序产出合计超过已知投入，请核对。")
        combined.update(processed_at=timezone.localdate(max(lot.performed_at for lot in lots)).isoformat())
        operation = anchor.ingot.order.production_order.operations.filter(sequence=sequence).first() if anchor.ingot.order.production_order_id else None
        capture = OutsourcingCapture.objects.create(ingot=anchor.ingot, operation=operation, version=anchor.ingot.version,
            mode="measurement", process=anchor.process, process_pass=anchor.process_pass,
            fingerprint=f"processing-lots:{anchor.ingot_id}:{sequence}:{anchor.upload_group}",
            archived_data=combined, archived_at=timezone.now(), archived_by=user.get_username(), recognition_status="accepted",
            context={"batch_aggregate": True, "factory": factory})
        OutsourcingRecord.objects.create(ingot=anchor.ingot, operation=operation, sequence=sequence,
            process=anchor.process, factory=factory, capture=capture, request_id=anchor.upload_group,
            input_weight=known_input if input_total is None else input_total, output_weight=output_total,
            performed_at=max(lot.performed_at for lot in lots), operator=user.get_username(),
            note=f"由{len(lots)}次已审核加工记录汇总，共{target}根；各批参数与照片见加工批次明细。")
        anchor.ingot.completed_steps = sequence
        anchor.ingot.current_weight = output_total
        from ..orders.factories import process_factory
        anchor.ingot.factory = process_factory(anchor.ingot, sequence + 1, factory) if sequence < len(anchor.ingot.order.steps) else factory
        anchor.ingot.version += 1
        anchor.ingot.save(update_fields=["completed_steps", "current_weight", "factory", "version"])


def batch_rows(ingot, sequence):
    from .drawing import DRAWING_LABELS
    from .forging import field_labels
    rows = []
    for lot in ingot.processing_lots.all():
        if lot.sequence != sequence:
            continue
        from ..reports.payloads import capture_photos
        photos = []
        for submission in ingot.public_photo_submissions.all():
            if submission.upload_group != lot.upload_group:
                continue
            photos.extend({"url": url, "status": "accepted", "session_id": str(lot.upload_group)} for url in capture_photos(submission.capture).values())
        labels = {**DRAWING_LABELS, **field_labels(lot.process)}
        rows.append({"id": str(lot.pk), "code": "JG-" + str(lot.pk)[:8].upper(), "quantity": lot.quantity,
            "factory": lot.factory, "performed_at": timezone.localtime(lot.performed_at).isoformat(),
            "input_weight": number(lot.input_weight), "output_weight": number(lot.output_weight),
            "values": lot.values, "parameters": [{"label": labels.get(key, key), "value": value} for key, value in lot.values.items()
                if value not in (None, "") and key not in ["quantity", "quantity_unit"]], "photos": photos,
            "operator": lot.confirmed_by.get_username() if lot.confirmed_by else "", "member_scope": "本次上报数量，未指定单根编号"})
    return rows


def enrich_report(data, ingot, sequence):
    rows = batch_rows(ingot, sequence)
    if not rows:
        return data
    lots = list(ingot.processing_lots.filter(sequence=sequence))
    state = progress(ingot, sequence)
    return {**data, "batches": rows, "batch_progress": state, "values": common_values(lots),
        "photos": [photo for row in rows for photo in row["photos"]], "missing_fields": [],
        "processing_date": "详见各批加工日期", "after_spec": "详见各批记录", "deformation_percent": None,
        "status": "recorded" if state["completed_quantity"] == state["target_quantity"] else "incomplete"}
