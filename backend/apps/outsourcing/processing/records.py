"""逐次报工、重量衔接与工序推进。"""
import uuid
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from apps.outsourcing.models import OutsourcingCapture, OutsourcingIngot, OutsourcingRecord, ProductionOperation
from ..constants import PROCESSES
from ..orders.factories import assign_ready_materials, bind_process_factory, process_factory, factory_name
from ..validation import (
    fail,
    identifier,
    ingot_object,
    weight,
)
from ..reports.weights import ZERO


def watermark_time(value, ingot):
    try:
        result = parse_datetime(str(value))
    except (ValueError, TypeError):
        result = None
    if not result:
        fail("请填写照片水印中的完整加工日期和时间。")
    if timezone.is_naive(result):
        result = timezone.make_aware(result)
    if ingot.produced_date and timezone.localdate(result) < ingot.produced_date:
        fail("水印时间不能早于钢锭生产日期。")
    if result > timezone.now() + timedelta(minutes=5):
        fail("水印时间晚于当前时间，请核对水印或拍照设备时间。")
    return result


@transaction.atomic
def record_batch(data):
    """按水印时间归档，可补录较早照片；重新核算整条重量链，批次全部成功或全部回滚。"""
    batch_id = identifier(data.get("request_id"))
    ingot = ingot_object(data.get("ingot_id"))
    items = data.get("items")
    if not isinstance(items, list) or not items or len(items) > 50:
        fail("每批请选择 1 至 50 张水印照片。")
    if any(not isinstance(item, dict) for item in items):
        fail("报工信息格式无效。")
    capture_ids = [identifier(item.get("capture_id")) for item in items]
    if len(set(capture_ids)) != len(capture_ids):
        fail("同一张照片不能在一批中重复归档。")
    existing_batch = list(OutsourcingRecord.objects.filter(batch_id=batch_id).select_related("capture"))
    if existing_batch:
        if any(record.ingot_id != ingot.pk for record in existing_batch) or {record.capture_id for record in existing_batch} != set(capture_ids):
            fail("批次编号已被其他报工使用。")
        return existing_batch
    if data.get("version") != ingot.version:
        fail("钢锭进度已更新，请刷新并重新核对本批照片。")
    operator = str(data.get("operator", "")).strip()
    if not operator or len(operator) > 80:
        fail("请填写经办人，最多 80 个字。")
    note = str(data.get("note", "")).strip()
    if len(note) > 500:
        fail("备注最多 500 个字。")
    factory = factory_name(data.get("factory"))
    history = list(ingot.records.select_related("capture__operation"))
    operations = {operation.sequence: operation for operation in ingot.order.production_order.operations.all()} if ingot.order.production_order_id else {}
    incoming = []
    for item, capture_id in zip(items, capture_ids):
        capture = OutsourcingCapture.objects.select_related("operation").filter(pk=capture_id).first()
        if capture and capture.mode in ["screenshot", "measurement"]:
            fail("软件截图自动归档为过程记录，不能作为称重完工记录。")
        if not capture or not capture.photo or capture.ingot_id != ingot.pk or capture.version != ingot.version or hasattr(capture, "record"):
            fail("部分照片与当前钢锭不匹配或已归档，请刷新核对。")
        if item.get("plate_code") != ingot.code or item.get("order_code") != ingot.order.code:
            fail("水印照片的钢锭编号或订单号不匹配，不能归入当前钢锭。")
        process = item.get("process")
        if process not in PROCESSES:
            fail("工序无效。")
        if capture.operation_id and (capture.operation.production_order_id != ingot.order.production_order_id or capture.operation.process != process or (item.get("operation_id") and str(capture.operation_id) != str(item["operation_id"]))):
            fail("照片关联的生产订单工序与本次报工不一致。")
        incoming.append(OutsourcingRecord(
            request_id=uuid.uuid5(batch_id, str(capture_id)), batch_id=batch_id, ingot=ingot, capture=capture,
            sequence=0, process=process, factory=factory, input_weight=ZERO, output_weight=weight(item.get("output_weight")),
            operator=operator, note=note, performed_at=watermark_time(item.get("watermark_at"), ingot),
        ))
    combined = sorted([*history, *incoming], key=lambda record: record.performed_at)
    if len(combined) > len(ingot.order.steps):
        fail("报工次数超过当前计划工序数，请核对重复照片或加工计划。")
    if len({record.performed_at for record in combined}) != len(combined):
        fail("同一钢锭存在相同的水印时间，无法判断先后，请核对并补全秒数。")
    current = ingot.initial_weight
    if current is None or any(record.output_weight is None for record in history):
        fail("原始履历缺少出厂或工序重量，不能重新核算重量链。请先核对原件。")
    for sequence, record in enumerate(combined, 1):
        operation = operations.get(sequence)
        if record.capture_id and record.capture.operation_id and (not operation or record.capture.operation_id != operation.pk):
            fail(f"照片已关联第 {record.capture.operation.sequence} 道工序，与水印时间排序后的位置不一致，请补齐较早工序照片。")
        if record.process != ingot.order.steps[sequence - 1]:
            fail(f"按水印时间排序后，第 {sequence} 道应为{PROCESSES[ingot.order.steps[sequence - 1]]}，请核对工序或补齐较早照片。")
        if record.output_weight > current:
            fail(f"第 {sequence} 道产物重量大于上道产物重量，请核对称重或水印时间。")
        bind_process_factory(ingot.order, sequence, record.factory)
        record.sequence = sequence
        record.operation = operation
        record.input_weight = current
        current = record.output_weight
    changed = OutsourcingIngot.objects.filter(pk=ingot.pk, version=ingot.version).update(
        current_weight=current, completed_steps=len(combined), version=ingot.version + 1, factory=process_factory(ingot, len(combined) + 1, combined[-1].factory) if len(combined) < len(ingot.order.steps) else combined[-1].factory,
    )
    if changed != 1:
        fail("钢锭进度已被其他人更新，请刷新重试。")
    # Free the unique (ingot, sequence) slots before inserting earlier historical photos.
    for record in history:
        OutsourcingRecord.objects.filter(pk=record.pk).update(sequence=record.sequence + 10000)
    for record in combined:
        record.save()
        assign_ready_materials(ingot.order, record.sequence, record.factory, operator, exclude_id=ingot.pk)
    return incoming


@transaction.atomic
def record_processing(data):
    request_id = identifier(data.get("request_id"))
    ingot = ingot_object(data.get("ingot_id"))
    existing = OutsourcingRecord.objects.filter(request_id=request_id).first()
    if existing:
        if existing.ingot_id != ingot.pk:
            fail("请求编号已被另一根钢锭使用。")
        return existing
    if data.get("version") != ingot.version:
        fail("钢锭进度已更新，请刷新并重新拍照报工。")
    if ingot.completed_steps >= len(ingot.order.steps):
        fail("该钢锭已完成加工，不能继续报工。")
    capture = OutsourcingCapture.objects.filter(pk=identifier(data.get("capture_id"))).first()
    if capture and capture.mode in ["screenshot", "measurement"]:
        fail("软件截图自动归档为过程记录，不能作为称重完工记录。")
    if not capture or capture.ingot_id != ingot.pk or capture.version != ingot.version or hasattr(capture, "record"):
        fail("照片与当前钢锭或工序不匹配，请重新上传。")
    if data.get("plate_code") != ingot.code or data.get("order_code") != ingot.order.code:
        fail("铭牌钢锭编号或订单编号不匹配，禁止归档到另一根钢锭。")
    process = data.get("process")
    if process != ingot.order.steps[ingot.completed_steps]:
        fail("加工工序与当前计划不符，请按工序顺序报工。")
    operation = ProductionOperation.objects.filter(production_order_id=ingot.order.production_order_id, sequence=ingot.completed_steps + 1).first() if ingot.order.production_order_id else None
    if capture.operation_id and (not operation or capture.operation_id != operation.pk):
        fail("照片关联的工序与当前加工道次不一致。")
    factory = factory_name(data.get("factory"))
    output = weight(data.get("output_weight"))
    if ingot.processing_lots.filter(sequence=ingot.completed_steps + 1).exists():
        fail("当前工序已按批入账，请继续审核本次加工上报，不能重复整批完工。")
    if ingot.current_weight is not None and output > ingot.current_weight:
        fail("产物总重量不能大于本次投入重量，请核对称重读数。")
    operator = str(data.get("operator", "")).strip()
    if not operator or len(operator) > 80:
        fail("请填写经办人，最多 80 个字。")
    note = str(data.get("note", "")).strip()
    if len(note) > 500:
        fail("备注最多 500 个字。")
    bind_process_factory(ingot.order, ingot.completed_steps + 1, factory)
    assign_ready_materials(ingot.order, ingot.completed_steps + 1, factory, operator, exclude_id=ingot.pk)
    next_factory = process_factory(ingot, ingot.completed_steps + 2, factory) if ingot.completed_steps + 1 < len(ingot.order.steps) else factory
    # Compare-and-swap also protects SQLite, whose select_for_update is a no-op.
    changed = OutsourcingIngot.objects.filter(pk=ingot.pk, version=ingot.version).update(
        current_weight=output, completed_steps=ingot.completed_steps + 1, version=ingot.version + 1, factory=next_factory,
    )
    if changed != 1:
        fail("钢锭进度已被其他人更新，请刷新重试。")
    return OutsourcingRecord.objects.create(
        request_id=request_id, ingot=ingot, capture=capture, operation=operation, sequence=ingot.completed_steps + 1,
        process=process, factory=factory, input_weight=ingot.current_weight, output_weight=output,
        operator=operator, note=note, performed_at=timezone.now(),
    )
