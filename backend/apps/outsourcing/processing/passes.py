"""照片按委外订单、工艺、加工次数归类，与称重完工进度分开。"""
from ..constants import PROCESSES
from ..validation import fail


PHOTO_PROCESSES = PROCESSES


def pass_number(value):
    if isinstance(value, bool) or not str(value).isdigit() or not 1 <= int(value) <= 1000:
        fail("加工次数必须是1至1000的整数。")
    return int(value)


def operation_pass(operation):
    return operation.production_order.operations.filter(process=operation.process, sequence__lte=operation.sequence).count()


def selection(ingot, process, number):
    if not isinstance(process, str) or process not in PHOTO_PROCESSES:
        fail("请选择有效的加工工序。")
    number = pass_number(number)
    sequence = sequence_for_pass(ingot.order.steps, process, number)
    if not ingot.order.production_order_id:
        return None, number
    operation = ingot.order.production_order.operations.filter(sequence=sequence, process=process).first()
    if not operation:
        fail("生产订单与委外批次的工艺路线不一致，请先核对工序。")
    return operation, number


def sequence_for_pass(steps, process, number):
    sequences = [index for index, item in enumerate(steps, 1) if item == process]
    if number > len(sequences):
        fail("该加工工序或次数不在订单路线中，补拍请归入已有工序。")
    return sequences[number - 1]


def pass_payload(process, number):
    return {"process": process, "process_pass": number, "label": f"{PHOTO_PROCESSES.get(process, process)} · 第 {number} 次"}
