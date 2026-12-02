"""委外业务输入校验与材料查询。"""
import json
import uuid
from decimal import Decimal, InvalidOperation
from rest_framework.exceptions import ValidationError
from apps.outsourcing.models import OutsourcingIngot


def fail(message):
    raise ValidationError({"detail": message})


def json_object(value):
    try:
        data = json.loads(value)
    except (ValueError, TypeError):
        fail("提交内容须为有效的 JSON 对象。")
    if not isinstance(data, dict):
        fail("提交内容须为有效的 JSON 对象。")
    return data


def identifier(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        fail("记录编号无效，请刷新后重试。")


def weight(value):
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result <= 0 or result >= Decimal("1000000000"):
            raise ValueError
        if result != result.quantize(Decimal(".001")):
            raise ValueError
        return result
    except (InvalidOperation, TypeError, ValueError):
        fail("产物总重量必须大于 0，最多保留三位小数，单位为 kg。")


def ingot_object(value):
    obj = OutsourcingIngot.objects.select_related("order__production_order").filter(pk=identifier(value)).first()
    if not obj:
        fail("钢锭不存在。")
    return obj
