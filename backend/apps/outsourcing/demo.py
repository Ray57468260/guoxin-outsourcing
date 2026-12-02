"""显式演示入口使用的模拟数据与图片；不用于真实订单识别。"""
import json
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from functools import lru_cache
import fitz
import qrcode
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from apps.outsourcing.models import OutsourcingIngot, OutsourcingOrder, OutsourcingRecord, ProductionOperation, ProductionOrder, OutsourcingProcessFactory
from .constants import PHOTO_KINDS, PROCESSES
from .orders.factories import photo_factory
from .orders.production import link_production_order
from .validation import fail
from .reports.weights import ZERO, number


DEMO_STEPS = ["forging", "hot-rolling", "annealing", "cold-drawing"]


DEMO_LOSS_RATES = {"forging": ".025", "annealing": ".004", "hot-rolling": ".032", "cold-drawing": ".012", "finishing": ".006"}


def demo_values(ingot, sequence):
    if not ingot.order.is_demo or sequence < 1 or sequence > len(ingot.order.steps):
        fail("该钢锭或工序没有模拟照片。")
    record = ingot.records.filter(sequence=sequence).first()
    process = ingot.order.steps[sequence - 1]
    if record:
        output = record.output_weight
    elif sequence > ingot.completed_steps:
        output = ingot.current_weight
        for next_sequence in range(ingot.completed_steps + 1, sequence + 1):
            output = (output * (1 - Decimal(DEMO_LOSS_RATES[ingot.order.steps[next_sequence - 1]]))).quantize(Decimal(".001"))
    else:
        fail("请刷新钢锭进度后重新取得模拟照片。")
    latest = ingot.records.order_by("-performed_at").first()
    base_time = latest.performed_at if latest else timezone.make_aware(datetime.combine(ingot.produced_date, time(8)))
    watermark_at = record.performed_at if record else base_time + timedelta(minutes=sequence - ingot.completed_steps)
    return {
        "plate_code": ingot.code, "order_code": ingot.order.code, "process": process,
        "output_weight": number(output), "sequence": sequence, "factory": str(ingot.factory),
        "photo_version": f"archived-{sequence}" if record else f"v{ingot.version}",
        "photo_factory": record.factory if record else ingot.factory,
        "watermark_at": timezone.localtime(watermark_at).isoformat(timespec="seconds"),
    }


@lru_cache(maxsize=256)
def render_demo_photo(kind, code, order_code, process, sequence, output_weight, photo_version, photo_factory, watermark_at, production_code=""):
    """可扫码的模拟证据图；图中显著标注模拟，不冒充真实工厂照片。"""
    doc = fitz.open()
    page = doc.new_page(width=800, height=480)
    page.draw_rect(page.rect, color=None, fill=(.94, .96, .99))
    page.draw_rect(fitz.Rect(28, 28, 772, 452), color=(.77, .82, .9), fill=(1, 1, 1), radius=.05)

    def text(x, y, content, size=20, color=(.16, .22, .34)):
        page.insert_text((x, y), str(content), fontname="china-s", fontsize=size, color=color)

    text(52, 69, f"模拟证据 / {PHOTO_KINDS.get(kind, '加工水印照片')}", 24)
    text(52, 105, "仅用于流程演示，不是真实生产照片", 16, (.65, .38, .12))
    if production_code:
        text(52, 127, f"生产订单 {production_code}", 14)
    if kind in ["plate", "watermark"]:
        qr = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(json.dumps({"version": 1, "ingot": code, "order": order_code, "production_order": production_code}, separators=(",", ":")))
        qr.make(fit=True)
        matrix = qr.get_matrix()
        size = 220 / len(matrix)
        for y, row in enumerate(matrix):
            for x, filled in enumerate(row):
                if filled:
                    page.draw_rect(fitz.Rect(510 + x * size, 140 + y * size, 510 + (x + 1) * size, 140 + (y + 1) * size), color=None, fill=(.04, .08, .14))
        text(52, 170, "钢锭编号", 17)
        text(52, 205, code, 23)
        text(52, 265, "委外单号", 17)
        text(52, 300, order_code, 21)
        if kind == "watermark":
            text(52, 345, f"第 {sequence} 道 · {PROCESSES[process]} / {output_weight} kg", 19)
            text(52, 385, f"水印时间 {watermark_at.replace('T', ' ')}", 19, (.13, .36, .65))
        else:
            text(52, 370, "整根追踪 / 编号随铭牌流转", 18)
    elif kind == "process":
        page.draw_rect(fitz.Rect(70, 165, 730, 280), color=(.39, .47, .58), fill=(.69, .74, .8), radius=.08)
        for x in range(105, 720, 100):
            page.draw_line((x, 175), (x + 20, 270), color=(.86, .88, .91), width=3)
        text(52, 335, f"第 {sequence} 道加工：{PROCESSES[process]}", 27)
        text(52, 385, code, 22)
    else:
        page.draw_rect(fitz.Rect(90, 145, 710, 330), color=(.14, .24, .29), fill=(.08, .16, .2), radius=.06)
        text(135, 255, f"{output_weight} kg", 48, (.25, .92, .71))
        text(52, 380, f"第 {sequence} 道产物合计 / {code}", 20)
    text(52, 426, f"照片批次 {photo_version} / {photo_factory}", 14, (.4, .48, .6))
    image = page.get_pixmap(alpha=False).tobytes("png")
    doc.close()
    return image


def demo_photo(ingot, sequence, kind):
    values = demo_values(ingot, sequence)
    return render_demo_photo(kind, ingot.code, ingot.order.code, values["process"], sequence, values["output_weight"], values["photo_version"], values["photo_factory"], values["watermark_at"], ingot.order.production_order.code if ingot.order.production_order_id else "")


def ensure_demo_production_orders():
    for order in OutsourcingOrder.objects.filter(is_demo=True, code__in=["WX-20261017-001", "WX-20261017-002"]):
        if order.production_order_id:
            continue
        quantity = order.ingots.aggregate(total=Sum("initial_weight"))["total"] or ZERO
        production, _ = ProductionOrder.objects.get_or_create(code=order.code.replace("WX-", "SC-", 1), defaults={
            "customer": order.customer, "product": order.product, "material": order.material,
            "batch": "VAR-01-20261017", "quantity": quantity, "due_date": order.due_date, "is_demo": True,
        })
        for sequence, process in enumerate(order.steps, 1):
            ProductionOperation.objects.get_or_create(production_order=production, sequence=sequence, defaults={"process": process})
        link_production_order(order.pk, {"production_order_id": str(production.pk)})


@transaction.atomic
def seed_demo():
    """幂等装入模拟数据；补齐生产订单关联，保留已有报工和 OA 数据。"""
    if OutsourcingOrder.objects.filter(code="WX-20261017-001").exists():
        OutsourcingOrder.objects.filter(code__in=["WX-20261017-001", "WX-20261017-002"], is_demo=True).update(material="316")
        OutsourcingOrder.objects.filter(code="WX-20261017-001", is_demo=True).update(product="不锈钢锻坯")
        ensure_demo_production_orders()
        return False
    factory_specs = [
        ("江南锻造厂（模拟）", DEMO_STEPS),
        ("华东精密棒材厂（模拟）", DEMO_STEPS),
        ("远航金属加工厂（模拟）", DEMO_STEPS),
    ]
    factories = [name for name, _processes in factory_specs]
    orders = [
        OutsourcingOrder.objects.create(code="WX-20261017-001", customer="示例客户甲（模拟）", product="不锈钢锻坯", material="316",
            steps=DEMO_STEPS, due_date=date(2026, 10, 28), is_demo=True),
        OutsourcingOrder.objects.create(code="WX-20261017-002", customer="示例客户乙（模拟）", product="精密钢棒", material="316",
            steps=DEMO_STEPS, due_date=date(2026, 10, 30), is_demo=True),
    ]
    for order, factory in zip(orders, factories):
        for sequence in range(1, len(order.steps) + 1):
            OutsourcingProcessFactory.objects.create(order=order, sequence=sequence, factory=factory)
    depths = [4, 4, 4, 3, 3, 2, 2, 1, 1, 1, 0, 0, 4, 4, 3, 2, 2, 1, 0, 0]
    now = timezone.now()
    for index, depth in enumerate(depths, 1):
        order = orders[0 if index <= 12 else 1]
        factory = factories[0 if index <= 12 else 1]
        initial = Decimal(1000 + index % 5 * 25)
        ingot = OutsourcingIngot.objects.create(
            code=f"VAR-01-20261017-{index:02d}", order=order, furnace="VAR-01", produced_date=date(2026, 10, 17),
            factory=factory, initial_weight=initial, current_weight=initial,
        )
        current = initial
        for sequence in range(1, depth + 1):
            process = order.steps[sequence - 1]
            rate = Decimal(".08") if index == 7 and sequence == 1 else Decimal(DEMO_LOSS_RATES[process])
            output = (current * (1 - rate)).quantize(Decimal(".001"))
            OutsourcingRecord.objects.create(
                request_id=uuid.uuid4(), ingot=ingot, sequence=sequence, process=process, factory=factory,
                input_weight=current, output_weight=output, operator="模拟工人张师傅" if index <= 12 else "模拟工人李师傅",
                performed_at=now - timedelta(minutes=100 - sequence * 15 + index),
                note="模拟历史加工记录" if rate <= Decimal(".05") else "模拟异常：单次损耗 8%，待核对称重照片。",
            )
            current = output
        ingot.current_weight = current
        ingot.completed_steps = depth
        ingot.version = depth + 1
        ingot.save(update_fields=["current_weight", "completed_steps", "version"])
    ensure_demo_production_orders()
    return True
