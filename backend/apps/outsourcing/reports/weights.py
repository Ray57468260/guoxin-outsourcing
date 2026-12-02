"""重量计算；缺失值保持未知，不以零代填。"""
from decimal import Decimal


ZERO = Decimal("0")


def number(value):
    return str(value.quantize(Decimal(".001"))) if value is not None else None


def total_weight(values):
    """原始资料缺重时，整组重量未知，不能按零计入损耗。"""
    values = list(values)
    return None if any(value is None for value in values) else sum(values, ZERO)


def weight_difference(before, after):
    return None if before is None or after is None else before - after


def percent(part, whole):
    if part is None or whole is None:
        return None
    return float((part / whole * 100).quantize(Decimal(".01"))) if whole else 0
