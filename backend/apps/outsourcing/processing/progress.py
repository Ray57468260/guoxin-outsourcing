"""管理员调试进度：路线不变，回撤留痕，向前调整复用逐道实际报工。"""
import json

from django.core import serializers
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.datastructures import MultiValueDict

from ..models import OutsourcingIngot, OutsourcingProgressAdjustment
from ..orders.factories import process_factory
from ..reports.payloads import process_route
from ..validation import fail, identifier, ingot_object
from . import editing


def detail(pk):
    ingot = ingot_object(pk)
    return {"ingot_id": str(ingot.pk), "material_code": ingot.code, "version": ingot.version,
        "completed_steps": ingot.completed_steps, "initial_weight": str(ingot.initial_weight) if ingot.initial_weight is not None else "",
        "current_weight": str(ingot.current_weight), "route": process_route(ingot),
        "history": [{"from": item.before_steps, "to": item.after_steps, "reason": item.reason,
            "actor": item.actor.get_username() if item.actor else "已删除账号", "time": item.created_at.isoformat()}
            for item in ingot.progress_adjustments.select_related("actor").all()[:10]]}


@transaction.atomic
def adjust(pk, data, user):
    if data.get("confirm") is not True:
        fail("请确认调试进度变更及其影响。")
    request_id = identifier(data.get("request_id"))
    ingot = ingot_object(pk)
    previous = OutsourcingProgressAdjustment.objects.filter(request_id=request_id).first()
    if previous:
        if previous.ingot_id != ingot.pk or previous.request_data != data:
            fail("该请求编号已用于其他调整，请重新打开页面。")
        return detail(pk)
    target = data.get("completed_steps")
    if type(target) is not int or not 0 <= target <= len(ingot.order.steps):
        fail("目标进度必须在订单工序范围内。")
    reason = data.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        fail("请填写调试调整原因（最多500字）。")
    if target == ingot.completed_steps:
        fail("目标进度与当前相同，无需调整。")
    if type(data.get("version")) is not int or OutsourcingIngot.objects.filter(pk=pk, version=data["version"]).update(version=F("version") + 1) != 1:
        fail("材料进度已更新，请刷新后重新调整。")
    ingot.refresh_from_db()
    before_steps = ingot.completed_steps
    if ingot.processing_lots.exists():
        fail("该材料已有按批加工记录，不能通过整批调试改写进度。")
    snapshot = {"current_weight": str(ingot.current_weight), "factory": str(ingot.factory),
        "records": json.loads(serializers.serialize("json", ingot.records.all()))}
    if target < before_steps:
        last = ingot.records.filter(sequence=target).first() if target else None
        expected = last.output_weight if last else ingot.initial_weight if not target else None
        weight = editing.optional_weight(data.get("current_weight"))
        if weight is None:
            weight = expected
        if weight is None:
            fail("回撤位置的重量未记录，请填写核实后的材料当前重量。")
        if expected is not None and weight != expected:
            fail("回撤后的重量须与该道实际产出（回撤到起点为出厂重量）一致。")
        # 原始流水完整存入审计快照；从现行流水撤出后，工作台、审核与二维码共用新的实际进度。
        ingot.records.filter(sequence__gt=target).delete()
        affected = {(step["process"], step["process_pass"]) for step in process_route(ingot) if step["sequence"] > target}
        for capture in ingot.captures.all():
            if (capture.process, capture.process_pass) not in affected:
                continue
            capture.context.setdefault("progress_reopens", []).append({"at": timezone.now().isoformat(), "by": user.pk,
                "review_confirmed_at": capture.context.get("review_confirmed_at"), "review_revision": capture.context.get("review_revision")})
            for key in ["review_confirmed_at", "review_confirmed_by", "review_revision"]:
                capture.context.pop(key, None)
            capture.save(update_fields=["context"])
        ingot.completed_steps = target
        ingot.current_weight = weight
        ingot.factory = process_factory(ingot, target + 1)
        ingot.save(update_fields=["completed_steps", "current_weight", "factory"])
    else:
        steps = data.get("steps")
        if not isinstance(steps, list) or len(steps) != target - before_steps:
            fail("向前调整须逐道填写实际加工日期与产出重量。")
        for sequence, row in zip(range(before_steps + 1, target + 1), steps):
            if not isinstance(row, dict) or row.get("sequence") != sequence:
                fail("请按订单路线逐道补录，不能跳过工序。")
            state = editing.get_detail(pk, sequence)
            editing.save_detail(pk, sequence, {"revision": state["revision"], "factory": state["factory"],
                "actual_completed": True, "performed_at": row.get("performed_at"), "output_weight": row.get("output_weight"),
                "input_weight": state["expected_input_weight"], "values": state["values"],
                "operator": user.get_username(), "note": "管理员调试进度：" + reason.strip()[:450]}, MultiValueDict())
    OutsourcingProgressAdjustment.objects.create(request_id=request_id, ingot=ingot, actor=user,
        reason=reason.strip(), before_steps=before_steps, after_steps=target, before=snapshot, request_data=data)
    return detail(pk)
