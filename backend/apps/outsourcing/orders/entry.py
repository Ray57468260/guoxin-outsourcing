"""真实委外批次录入：订单路线、材料、加工厂及质量原件。"""
import uuid
from datetime import date
from pathlib import Path

import fitz
from django.db import transaction

from apps.outsourcing.models import OutsourcingIngot, OutsourcingOrder, ProductionOrder
from ..constants import PROCESSES
from .factories import bind_process_factory, factory_name
from ..validation import fail, identifier, weight


def text(data, key, label, limit, required=True):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
        fail(f"请填写有效的{label}，最多{limit}个字。")
    return value.strip()


def quality_document(upload, production):
    if not upload:
        return None
    if production.quality_file:
        fail("该生产订单已有质量原件，请使用已有原件，或为不同原件登记独立生产订单。")
    if upload.size > 50 * 1024 * 1024 or Path(upload.name).suffix.lower() != ".pdf":
        fail("质量原件须为PDF，大小不超过50MB。")
    try:
        with fitz.open(stream=upload.read(), filetype="pdf") as document:
            if document.is_encrypted or not document.page_count:
                fail("质量原件为空或已加密，请上传可读取的PDF。")
            pages = document.page_count
    except (RuntimeError, ValueError):
        fail("质量原件无法读取，请检查PDF文件。")
    upload.seek(0)
    return {"order_code": production.code, "customer": production.customer, "material": production.material,
            "page_count": pages, "process_records": [], "quality_results": [], "chemistry": [], "deliveries": [], "sections": [],
            "note": "原始文件已归档；工艺读数和检验结果须经核对或识别后录入，未从计划数据推算。"}


def create_batch(data, upload=None):
    code = text(data, "code", "委外批次号", 60)
    production = ProductionOrder.objects.prefetch_related("operations").filter(pk=identifier(data.get("production_order_id"))).first()
    if not production:
        fail("请选择已有生产订单。")
    if OutsourcingOrder.objects.filter(code=code).exists():
        fail("委外批次号已存在。")
    operations = list(production.operations.all())
    if not operations:
        fail("生产订单尚未配置工艺路线。")
    factories = data.get("factories", [])
    if not isinstance(factories, list) or any(not isinstance(item, dict) for item in factories):
        fail("工序分派格式无效。")
    assigned = {}
    for item in factories:
        sequence = item.get("sequence")
        if type(sequence) is not int or not 1 <= sequence <= len(operations) or sequence in assigned:
            fail("工序分派的道次无效或重复。")
        factory = factory_name(item.get("factory"))
        assigned[sequence] = factory
    if 1 not in assigned:
        fail("请分派第一道工序的加工厂。")
    materials = data.get("materials")
    if not isinstance(materials, list) or not 1 <= len(materials) <= 200 or any(not isinstance(item, dict) for item in materials):
        fail("请登记1至200项材料。")
    rows, codes = [], set()
    for item in materials:
        material_code = text(item, "code", "材料编号", 80)
        if material_code in codes or OutsourcingIngot.objects.filter(code=material_code).exists():
            fail(f"材料编号{material_code}重复，请核对。")
        codes.add(material_code)
        produced = item.get("produced_date")
        try:
            produced = date.fromisoformat(produced) if produced else None
        except (ValueError, TypeError):
            fail("材料生产日期格式无效。")
        rows.append({"code": material_code, "furnace": text(item, "furnace", "炉号", 40),
                     "initial_weight": weight(item.get("initial_weight")), "produced_date": produced})
    document_data = quality_document(upload, production)
    saved_file = None
    try:
        with transaction.atomic():
            # 同一生产订单下的批次共用计划重量，在写入前再次核对。
            previous = list(OutsourcingIngot.objects.filter(order__production_order=production).values_list("initial_weight", flat=True))
            if any(value is None for value in previous):
                fail("该生产订单已有材料缺少出厂重量，请核对后再新增批次。")
            if sum(previous) + sum(item["initial_weight"] for item in rows) > production.quantity:
                fail("材料出厂重量合计超过生产计划重量，请核对。")
            order = OutsourcingOrder.objects.create(code=code, production_order=production, customer=production.customer,
                product=production.product, material=production.material, steps=[item.process for item in operations], due_date=production.due_date)
            for sequence, factory in assigned.items():
                bind_process_factory(order, sequence, factory)
            OutsourcingIngot.objects.bulk_create([OutsourcingIngot(order=order, factory=assigned[1], current_weight=item["initial_weight"], **item) for item in rows])
            if upload:
                production.quality_file.save(f"{uuid.uuid4().hex}.pdf", upload, save=False)
                saved_file = production.quality_file
                production.quality_data = document_data
                production.save(update_fields=["quality_file", "quality_data"])
        return order
    except Exception:
        if saved_file:
            saved_file.delete(save=False)
        raise
