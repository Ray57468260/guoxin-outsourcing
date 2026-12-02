"""单根固定标识。扫码只定位所属材料，不代表逐根确认加工完成。"""
from django.db import transaction
from django.db.models import F

from ..models import MaterialPiece, OutsourcingIngot
from ..validation import fail
from .materials import code_payload


@transaction.atomic
def create(ingot, data):
    if not isinstance(data, dict) or set(data) != {"quantity"}:
        fail("请填写需要生成单根码的材料根数。")
    quantity = data["quantity"]
    if type(quantity) is not int or not 1 <= quantity <= 500:
        fail("单根标签数量须为1至500的整数。")
    OutsourcingIngot.objects.filter(pk=ingot.pk).update(version=F("version"))
    existing = ingot.pieces.count()
    if existing:
        if existing != quantity:
            fail(f"已生成{existing}个固定单根码，不能重新编号，请核对材料数量。")
        return
    MaterialPiece.objects.bulk_create([MaterialPiece(ingot=ingot, number=number) for number in range(1, quantity + 1)])


def payload(ingot):
    return {"pieces": [dict(code_payload(ingot, token=piece.photo_code, label=piece.code), number=piece.number)
                       for piece in ingot.pieces.select_related("ingot")]}
