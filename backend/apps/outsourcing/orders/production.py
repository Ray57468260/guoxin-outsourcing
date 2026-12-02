"""生产订单、工艺路线及关联信息。"""
from datetime import date
from django.db import transaction
from django.db.models import Sum
from apps.outsourcing.models import OutsourcingCapture, OutsourcingIngot, OutsourcingOrder, OutsourcingRecord, ProductionOperation, ProductionOrder
from ..constants import PROCESSES
from ..validation import fail, identifier, weight
from ..reports.weights import ZERO, number


def step_labels(steps):
    seen = {}
    labels = []
    for process in steps:
        seen[process] = seen.get(process, 0) + 1
        unit = "道次" if process in ["cold-drawing", "hot-rolling"] else "次"
        labels.append(f"{PROCESSES[process]} · 第 {seen[process]} {unit}")
    return labels


def production_link(order):
    production = order.production_order
    document = None
    if production and production.quality_file:
        # 原始识别结果与核对快照留在服务端，不随每项材料反复发送整份档案。
        document = {key: value for key, value in production.quality_data.items() if key not in ["extraction", "reviewed_data", "date_recognitions"]}
        document["url"] = production.quality_file.url
    return {"production_order_id": str(production.pk) if production else None,
            "production_order_code": production.code if production else "",
            "production_batch": production.batch if production else "",
            "quality_document": document}


def operation_payload(operation):
    return {"id": str(operation.pk), "sequence": operation.sequence, "process": operation.process,
            "requirements": operation.requirements,
            "label": f"第 {operation.sequence} 道 · {PROCESSES[operation.process]}"}


def production_order_payload(order):
    return {"id": str(order.pk), "code": order.code, "customer": order.customer, "product": order.product,
            "has_quality_document": bool(order.quality_file),
            "material": order.material, "batch": order.batch, "quantity": number(order.quantity),
            "due_date": str(order.due_date), "is_demo": order.is_demo,
            "operations": [operation_payload(operation) for operation in order.operations.all()]}


@transaction.atomic
def create_production_order(data):
    values = {}
    for key, label, limit in [("code", "生产订单号", 60), ("product", "产品名称", 120),
                              ("material", "材质", 60), ("batch", "生产批次", 80), ("customer", "客户", 120)]:
        value = data.get(key, "")
        if not isinstance(value, str) or len(value.strip()) > limit or (key != "customer" and not value.strip()):
            fail(f"请填写有效的{label}，最多 {limit} 个字。")
        values[key] = value.strip()
    if ProductionOrder.objects.filter(code=values["code"]).exists():
        fail("生产订单号已存在，请选择已有订单。")
    try:
        values["due_date"] = date.fromisoformat(str(data.get("due_date", "")))
    except ValueError:
        fail("请填写有效的计划完成日期。")
    processes = data.get("processes")
    if not isinstance(processes, list) or not 1 <= len(processes) <= 50 or any(not isinstance(process, str) or process not in PROCESSES for process in processes):
        fail("请选择 1 至 50 道有效的委外工序，重复加工应分别列出。")
    order = ProductionOrder.objects.create(**values, quantity=weight(data.get("quantity")))
    ProductionOperation.objects.bulk_create([ProductionOperation(production_order=order, sequence=index, process=process)
                                            for index, process in enumerate(processes, 1)])
    return order


@transaction.atomic
def link_production_order(order_id, data):
    order = OutsourcingOrder.objects.filter(pk=identifier(order_id)).first()
    production = ProductionOrder.objects.prefetch_related("operations").filter(pk=identifier(data.get("production_order_id"))).first()
    if not order or not production:
        fail("委外单或生产订单不存在。")
    if order.production_order_id == production.pk:
        return order
    operations = list(production.operations.all())
    if order.product != production.product or order.material != production.material:
        fail("生产订单的产品或材质与委外单不一致。")
    if order.steps != [operation.process for operation in operations]:
        fail("生产订单的委外工序顺序与当前委外单不一致，请核对工艺路线。")
    assigned = OutsourcingIngot.objects.filter(order__production_order=production).exclude(order=order).aggregate(total=Sum("initial_weight"))["total"] or ZERO
    requested = order.ingots.aggregate(total=Sum("initial_weight"))["total"] or ZERO
    if assigned + requested > production.quantity:
        fail("关联后的材料出厂重量超过生产订单计划重量，请核对订单。")
    updated = OutsourcingOrder.objects.filter(pk=order.pk, production_order_id=order.production_order_id).update(production_order=production)
    if updated != 1:
        fail("订单关联已变化，请刷新后重试。")
    for operation in operations:
        OutsourcingRecord.objects.filter(ingot__order=order, sequence=operation.sequence).update(operation=operation)
        OutsourcingCapture.objects.filter(ingot__order=order, operation__sequence=operation.sequence).update(operation=operation)
    order.production_order = production
    return order


def capture_operation(data, ingot):
    if data.get("production_order_id") and str(ingot.order.production_order_id) != str(data["production_order_id"]):
        fail("照片的生产订单与材料归属不一致。")
    if not data.get("operation_id"):
        if data.get("production_order_id"):
            fail("请选择照片对应的具体工序道次。")
        return None  # 保留已有三照片及历史批量报工接口。
    operation = ProductionOperation.objects.filter(pk=identifier(data["operation_id"]), production_order_id=ingot.order.production_order_id).first()
    if not operation:
        fail("所选工序不属于该材料的生产订单。")
    return operation


def qr_payload(ingot):
    return {"version": 1, "ingot": ingot.code, "order": ingot.order.code, **production_link(ingot.order)}
