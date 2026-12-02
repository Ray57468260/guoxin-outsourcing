"""工作台查询、批次任务与重量统计。"""
from decimal import Decimal

from django.db.models import Prefetch

from ..models import (
    OutsourcingCapture,
    OutsourcingIngot,
    OutsourcingOrder,
    ProductionOrder,
)
from ..constants import PROCESSES
from .payloads import ingot_payload, processing_dates
from ..orders.production import production_link, production_order_payload, step_labels
from ..validation import fail, identifier
from .weights import ZERO, number, percent, total_weight, weight_difference


def has_started(ingot):
    return bool(ingot.completed_steps or ingot.processing_lots.all())


def execution_batches(ingots, orders):
    """现有委外单作为执行批次；工序累计产出与当前库存分别统计，单位均为 kg。"""
    batches, tasks = [], []
    for order in orders:
        group = [ingot for ingot in ingots if ingot.order_id == order.pk]
        if not group:
            continue
        records = [record for ingot in group for record in ingot.records.all()]
        finished = [ingot for ingot in group if ingot.completed_steps == len(order.steps)]
        initial = total_weight(ingot.initial_weight for ingot in group)
        retained = total_weight(ingot.current_weight for ingot in group)
        finished_initial = total_weight(ingot.initial_weight for ingot in finished)
        finished_weight = total_weight(ingot.current_weight for ingot in finished)
        waiting_weight = total_weight(ingot.current_weight for ingot in group if not has_started(ingot))
        meta = {
            "order_id": str(order.pk), "order_code": order.code, **production_link(order),
            "material": order.material, "product": order.product, "due_date": str(order.due_date) if order.due_date else None,
        }
        batches.append({
            **meta, "id": str(order.pk), "code": order.code, "customer": order.customer, "is_demo": order.is_demo,
            **processing_dates([*records, *(lot for ingot in group for lot in ingot.processing_lots.all())]),
            "count": len(group), "completed": len(finished),
            "initial_weight": number(initial), "retained_weight": number(retained),
            "waiting_weight": number(waiting_weight),
            "processing_weight": number(total_weight(ingot.current_weight for ingot in group if has_started(ingot) and ingot not in finished)),
            "unfinished_weight": number(total_weight(ingot.current_weight for ingot in group if ingot not in finished)), "finished_weight": number(finished_weight),
            "finished_initial": number(finished_initial), "loss": number(weight_difference(initial, retained)),
            "loss_rate": percent(weight_difference(initial, retained), initial),
            "yield_rate": percent(finished_weight, finished_initial) if finished else None,
            # 完工占比以同批出厂重量加权，避免不同规格材料按根数等权。
            "completion_rate": 100.0 if len(finished) == len(group) else percent(finished_initial, initial),
        })
        operations = {operation.sequence: operation for operation in order.production_order.operations.all()} if order.production_order_id else {}
        for sequence, process in enumerate(order.steps, 1):
            completed_records = [record for record in records if record.sequence == sequence]
            partial_lots = [lot for ingot in group if not any(record.ingot_id == ingot.pk for record in completed_records)
                            for lot in ingot.processing_lots.all() if lot.sequence == sequence]
            measured_records = [*completed_records, *partial_lots]
            from ..processing.lots import progress as lot_progress
            quantities = [lot_progress(ingot, sequence) for ingot in group]
            has_lots = any(item["batch_count"] for item in quantities)
            target_quantity = sum(item["target_quantity"] for item in quantities) if quantities and all(item["target_quantity"] for item in quantities) else None
            completed_quantity = sum(item["target_quantity"] if ingot.completed_steps >= sequence and item["target_quantity"] else item["completed_quantity"]
                                     for ingot, item in zip(group, quantities))
            passed = [ingot for ingot in group if ingot.completed_steps >= sequence]
            ready = [ingot for ingot in group if ingot.completed_steps == sequence - 1]
            not_arrived = [ingot for ingot in group if ingot.completed_steps < sequence - 1]
            input_weight = total_weight(record.input_weight for record in measured_records)
            output_weight = total_weight(record.output_weight for record in measured_records)
            completed_initial = total_weight(ingot.initial_weight for ingot in group if ingot.completed_steps >= sequence)
            assignment = next((item for item in order.process_factories.all() if item.sequence == sequence), None)
            factory_names = {record.factory for record in completed_records} | {item.factory for item in ready}
            factory_name = "待确认"
            if assignment:
                factory_name = assignment.factory
            elif len(factory_names) == 1:
                factory_name = next(iter(factory_names))
            ready_factories = {}
            for ingot in ready:
                key = str(ingot.factory)
                entry = ready_factories.setdefault(key, {"name": ingot.factory, "weight": ZERO, "count": 0})
                entry["weight"] = total_weight([entry["weight"], ingot.current_weight])
                entry["count"] += 1
            tasks.append({
                **meta, "id": f"{order.pk}:{sequence}", "sequence": sequence, "process": process,
                **processing_dates(measured_records),
                "completed_quantity": completed_quantity if has_lots else None,
                "target_quantity": target_quantity if has_lots else None,
                "label": f"第 {sequence} 道 · {PROCESSES[process]}",
                "factory": factory_name,
                "operation_id": str(operations[sequence].pk) if sequence in operations else None,
                "count": len(group), "completed": len(passed), "ready_count": len(ready),
                "not_arrived_count": len(not_arrived),
                "ready_weight": number(total_weight(ingot.current_weight for ingot in ready)),
                "input_weight": number(input_weight), "output_weight": number(output_weight),
                "loss": number(weight_difference(input_weight, output_weight)), "loss_rate": percent(weight_difference(input_weight, output_weight), input_weight),
                "yield_rate": percent(output_weight, input_weight) if completed_records else None,
                "completion_rate": percent(Decimal(completed_quantity), Decimal(target_quantity)) if has_lots and target_quantity else 100.0 if len(passed) == len(group) else percent(completed_initial, initial),
                "status": "completed" if len(passed) == len(group) else "processing" if passed or measured_records else "waiting",
                "ready_factories": [{**entry, "weight": number(entry["weight"])} for entry in ready_factories.values()],
                "processed_factories": sorted({record.factory for record in completed_records}),
            })
    return batches, tasks


def analytics(ingots, orders):
    records = [record for ingot in ingots for record in ingot.records.all()]
    completed = [ingot for ingot in ingots if ingot.completed_steps == len(ingot.order.steps)]
    initial = total_weight(ingot.initial_weight for ingot in ingots)
    retained = total_weight(ingot.current_weight for ingot in ingots)
    finished_initial = total_weight(ingot.initial_weight for ingot in completed)
    finished_weight = total_weight(ingot.current_weight for ingot in completed)
    step_count = max((len(ingot.order.steps) for ingot in ingots), default=0)
    same_route = len({tuple(ingot.order.steps) for ingot in ingots}) == 1
    labels = step_labels(ingots[0].order.steps) if ingots and same_route else [f"第 {index + 1} 道加工" for index in range(step_count)]
    progress_funnel = [{"name": "半成品出厂", "value": len(ingots)}]
    mass_funnel = [{"name": "半成品出厂", "value": float(finished_initial) if finished_initial is not None else None, "loss": 0, "loss_rate": 0}]
    for index in range(step_count):
        progress_funnel.append({"name": labels[index], "value": sum(ingot.completed_steps > index for ingot in ingots)})
        # Only compare the same completed cohort; unfinished ingots never become apparent loss.
        cohort_records = [record for ingot in completed for record in ingot.records.all() if record.sequence == index + 1]
        input_weight = total_weight(record.input_weight for record in cohort_records)
        output_weight = total_weight(record.output_weight for record in cohort_records)
        loss = weight_difference(input_weight, output_weight)
        mass_funnel.append({"name": labels[index], "value": float(output_weight) if output_weight is not None else None, "loss": float(loss) if loss is not None else None, "loss_rate": percent(loss, input_weight)})
    losses = []
    for process, label in PROCESSES.items():
        group = [record for record in records if record.process == process]
        if group:
            input_weight = total_weight(record.input_weight for record in group)
            lost = total_weight(weight_difference(record.input_weight, record.output_weight) for record in group)
            losses.append({"process": label, "rounds": len(group), "loss": number(lost), "loss_rate": percent(lost, input_weight)})
    order_rows = []
    for order in orders:
        group = [ingot for ingot in ingots if ingot.order_id == order.pk]
        if not group:
            continue
        total_steps = sum(len(ingot.order.steps) for ingot in group)
        order_rows.append({
            "id": str(order.pk), "code": order.code, "customer": order.customer, "product": order.product,
            **production_link(order),
            "material": order.material, "due_date": str(order.due_date) if order.due_date else None, "is_demo": order.is_demo,
            "count": len(group), "completed": sum(ingot.completed_steps == len(order.steps) for ingot in group),
            "progress": percent(Decimal(sum(ingot.completed_steps for ingot in group)), Decimal(total_steps)),
            "step_labels": step_labels(order.steps),
            "stages": [sum(ingot.completed_steps == index for ingot in group) for index in range(len(order.steps) + 1)],
        })
    batches, tasks = execution_batches(ingots, orders)
    waiting_weight = total_weight(ingot.current_weight for ingot in ingots if not has_started(ingot))
    return {
        "summary": {"count": len(ingots), "completed": len(completed), "record_count": len(records),
                    "initial_weight": number(initial), "retained_weight": number(retained), "loss": number(weight_difference(initial, retained)),
                    "loss_rate": percent(weight_difference(initial, retained), initial), "finished_weight": number(finished_weight),
                    "in_process_weight": number(total_weight(ingot.current_weight for ingot in ingots if ingot not in completed)), "finished_initial": number(finished_initial),
                    "yield_rate": percent(finished_weight, finished_initial), "completion_rate": percent(Decimal(len(completed)), Decimal(len(ingots))),
                    "high_loss_count": sum((weight_difference(record.input_weight, record.output_weight)) / record.input_weight > Decimal(".05") for record in records if record.input_weight is not None and record.output_weight is not None),
                    "batch_count": len(batches), "open_batch_count": sum(batch["completed"] < batch["count"] for batch in batches),
                    "waiting_weight": number(waiting_weight), "processing_weight": number(total_weight(ingot.current_weight for ingot in ingots if has_started(ingot) and ingot not in completed)),
                    "weight_completion_rate": 100.0 if ingots and len(completed) == len(ingots) else percent(finished_initial, initial)},
        "progress_funnel": progress_funnel, "mass_funnel": mass_funnel,
        "loss_by_process": losses, "order_progress": order_rows, "batches": batches, "operation_tasks": tasks,
    }


def workspace(order_id=None):
    orders = list(
        OutsourcingOrder.objects.select_related("production_order").prefetch_related("production_order__operations", 'process_factories')
    )
    selected = identifier(order_id) if order_id else None
    if selected and not any(order.pk == selected for order in orders):
        fail("所选订单不存在。")
    queryset = OutsourcingIngot.objects.select_related("order__production_order")
    if selected:
        queryset = queryset.filter(order_id=selected)
    pending_captures = (
        OutsourcingCapture.objects.filter(record__isnull=True)
        .select_related("operation")
        .prefetch_related("extra_images")
        .order_by("operation__sequence", "created_at")
    )
    ingots = list(queryset.prefetch_related("order__production_order__operations", 'order__process_factories', "public_photo_submissions", "public_photo_submissions__capture", "public_photo_submissions__capture__extra_images", 'processing_lots', "processing_lots__confirmed_by", "captures__extra_images", 'records', "records__capture__operation", "records__capture__ingot__order__production_order", "records__capture__extra_images", "records__operation", "process_reports", Prefetch("captures", queryset=pending_captures, to_attr="pending_captures")))
    return {
        "processes": PROCESSES,
        "factories": sorted({item.factory for order in orders for item in order.process_factories.all() if item.factory}
                            | {ingot.factory for ingot in ingots if ingot.factory}
                            | {record.factory for ingot in ingots for record in ingot.records.all() if record.factory}),
        "orders": [{"id": str(order.pk), "code": order.code, "product": order.product, "steps": order.steps, "is_demo": order.is_demo, **production_link(order)} for order in orders],
        "production_orders": [production_order_payload(order) for order in ProductionOrder.objects.prefetch_related("operations")],
        "ingots": [ingot_payload(ingot) for ingot in ingots],
        **analytics(ingots, orders),
    }
