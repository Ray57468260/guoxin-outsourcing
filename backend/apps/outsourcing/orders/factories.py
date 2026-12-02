"""加工厂名称随订单工序保存，不使用供应商库。"""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.outsourcing.models import (
    ProcessTrackingRecord,
    OutsourcingIngot, OutsourcingOrder, OutsourcingProcessFactory, OutsourcingRecord,
    OutsourcingCapture, ProcessingLot,
)
from ..validation import fail, identifier, ingot_object


def factory_name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120:
        fail("请填写加工厂名称，最多120个字。")
    return value.strip()


def process_factory(ingot, sequence, fallback=None):
    assignment = OutsourcingProcessFactory.objects.filter(order=ingot.order, sequence=sequence).first()
    return assignment.factory if assignment else fallback or ingot.factory


def photo_factory(ingot, sequence, supplied=None):
    assignment = OutsourcingProcessFactory.objects.filter(order=ingot.order, sequence=sequence).first()
    if assignment:
        name = assignment.factory
    else:
        names = set(OutsourcingRecord.objects.filter(ingot__order=ingot.order, sequence=sequence).values_list("factory", flat=True))
        if not names and supplied:
            return factory_name(supplied)
        if len(names) != 1:
            fail("订单尚未填写该工序的加工厂。")
        name = names.pop()
    if not name:
        fail("订单尚未填写该工序的加工厂。")
    if supplied and factory_name(supplied) != name:
        fail("加工厂与订单工序记录不一致，请核对订单。")
    return name


def order_factory_payload(order):
    assigned = {item.sequence: item.factory for item in order.process_factories.all()}
    return [{"sequence": sequence, "process": process, "factory": assigned.get(sequence, "")}
            for sequence, process in enumerate(order.steps, 1)]


def bind_process_factory(order, sequence, factory, allow_change=False):
    name = factory_name(factory)
    assignment, created = OutsourcingProcessFactory.objects.get_or_create(order=order, sequence=sequence, defaults={"factory": name})
    if not created and assignment.factory == name:
        return
    if not created and not allow_change:
        fail("加工厂与订单工序记录不一致。")
    if not created:
        assignment.factory = name
        assignment.save(update_fields=["factory"])
    OutsourcingRecord.objects.filter(ingot__order=order, sequence=sequence).update(factory=name)
    ProcessingLot.objects.filter(ingot__order=order, sequence=sequence).update(factory=name)
    process = order.steps[sequence - 1]
    process_pass = order.steps[:sequence].count(process)
    captures = OutsourcingCapture.objects.filter(ingot__order=order).filter(
        Q(operation__sequence=sequence) | Q(process=process, process_pass=process_pass) | Q(record__sequence=sequence)
    ).distinct()
    for capture in captures:
        capture.context["factory"] = name
        capture.save(update_fields=["context"])
    for report in ProcessTrackingRecord.objects.filter(ingot__order=order, process=process, process_pass=process_pass):
        report.data["factory"] = name
        if report.data.get("verified_data"):
            report.data["verified_data"].setdefault("fields", {})["factory"] = name
        report.save(update_fields=["data", "updated_at"])
    if sequence == len(order.steps):
        OutsourcingIngot.objects.filter(order=order, completed_steps=sequence).update(factory=name)


def assign_ready_materials(order, sequence, factory, operator, exclude_id=None):
    ready = OutsourcingIngot.objects.filter(order=order, completed_steps=sequence - 1).exclude(factory=factory)
    if exclude_id:
        ready = ready.exclude(pk=exclude_id)
    for ingot in ready:
        history = [*ingot.assignments, {"factory": factory, "previous_factory": ingot.factory,
            "operator": operator, "time": timezone.now().isoformat(), "after_step": ingot.completed_steps}]
        if OutsourcingIngot.objects.filter(pk=ingot.pk, version=ingot.version).update(
            factory=factory, assignments=history, version=ingot.version + 1,
        ) != 1:
            fail("材料分派状态已更新，请刷新重试。")


@transaction.atomic
def update_order_factories(order_id, data):
    order = OutsourcingOrder.objects.select_for_update().filter(pk=identifier(order_id)).first()
    if not order:
        fail("委外订单不存在。")
    items = data.get("assignments") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) != len(order.steps):
        fail("请提交订单全部工序的加工厂信息。")
    if [item.get("sequence") for item in items if isinstance(item, dict)] != list(range(1, len(order.steps) + 1)):
        fail("工序道次无效，请刷新订单后重试。")
    current = {item.sequence: item.factory for item in order.process_factories.all()}
    for item in items:
        sequence = item["sequence"]
        value = item.get("factory", "")
        if value == "":
            if sequence == 1 or sequence in current:
                fail(f"请填写第{sequence}道工序的加工厂。")
            continue
        name = factory_name(value)
        if current.get(sequence) == name:
            continue
        bind_process_factory(order, sequence, name, allow_change=True)
        OutsourcingIngot.objects.filter(order=order, completed_steps=sequence - 1).update(factory=name)
    return order_factory_payload(order)


@transaction.atomic
def assign_factory(data):
    items = data.get("ingots")
    if not isinstance(items, list) or not items or len(items) > 200:
        fail("请选择1至200项材料。")
    factory = factory_name(data.get("factory"))
    operator = data.get("operator", "")
    if not isinstance(operator, str) or not operator.strip() or len(operator.strip()) > 80:
        fail("请填写经办人，最多80个字。")
    seen, tasks = set(), {}
    for item in items:
        if not isinstance(item, dict):
            fail("材料分派数据无效。")
        ingot = ingot_object(item.get("id"))
        if ingot.pk in seen:
            fail("同一项材料不能重复分派。")
        seen.add(ingot.pk)
        if item.get("version") != ingot.version:
            fail("部分材料进度已更新，请刷新后重试。")
        if ingot.completed_steps >= len(ingot.order.steps):
            fail("已完成加工的材料不能重新分派。")
        tasks[(ingot.order_id, ingot.completed_steps + 1)] = ingot.order
    for (_, sequence), order in tasks.items():
        bind_process_factory(order, sequence, factory, allow_change=True)
        assign_ready_materials(order, sequence, factory, operator.strip())
