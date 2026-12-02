"""加工编辑与工艺记录表共用的实际记录字段。"""
from decimal import Decimal

from django.db.models import Q

from .payloads import record_payload


EXCLUDED_FIELDS = {"processed_at", "measured_at", "weight_kg"}
FIELD_OPTIONS = {
    "section_shape": {"round": "圆形", "rectangle": "矩形"},
    "weight_basis": {"unknown": "未确认", "net": "净重", "gross": "毛重"},
    "weight_unit": {"kg": "千克", "t": "吨", "g": "克"},
}


def editable_fields(process, captures, report_data):
    from ..processing.drawing import DRAWING_LABELS
    from ..processing.forging import field_labels

    labels = field_labels(process) if process in ["forging", "hot-rolling", "annealing"] else DRAWING_LABELS
    values = {}
    for capture in captures:
        if capture.archived_at:
            values.update(capture.archived_data)
    values.update(report_data.get("values", {}))
    # 跨工序识别字段保留在归档内；日期和产出重量使用加工明细字段。
    values = {key: values.get(key, "") for key in labels if key not in EXCLUDED_FIELDS
              and isinstance(values.get(key), (str, int, float, type(None)))}
    return labels, values


def display_value(key, value):
    if value in (None, ""):
        return "未记录"
    value = str(value)
    value = FIELD_OPTIONS.get(key, {}).get(value, value)
    if key.endswith("_c"):
        return f"{value} ℃"
    if key == "hold_minutes":
        return f"{value} 分钟"
    return value


def field_group(key, label, fields):
    fields = [{"key": name, "label": title, "value": display_value(name, value)} for name, title, value in fields]
    return {"key": key, "label": label, "rows": [fields[index:index + 2] for index in range(0, len(fields), 2)]}


def with_record_fields(data, ingot, sequence):
    if data.get("batches"):
        return data
    process = ingot.order.steps[sequence - 1]
    number = ingot.order.steps[:sequence].count(process)
    record = ingot.records.filter(sequence=sequence).select_related("capture").first()
    match = Q(operation__sequence=sequence) | Q(process=process, process_pass=number)
    if record and record.capture_id:
        match |= Q(pk=record.capture_id)
    captures = ingot.captures.filter(match).order_by("created_at", "pk")
    labels, values = editable_fields(process, captures, data)
    actual = record_payload(record) if record else {}
    # 尚未称重完工的照片汇总仍可显示已归档的日期、重量，不将要求当作实际值。
    stamp = actual.get("performed_at") if record else data.get("processing_date")
    output = actual.get("output_weight") if record else data.get("values", {}).get("weight_kg")
    loss = actual.get("loss")
    if loss is not None:
        loss = format(Decimal(str(loss)), ".3f")
    groups = [field_group("record", "加工明细", [
        ("performed_at", "实际加工时间", stamp),
        ("operator", "操作人员", actual.get("operator")),
        ("input_weight", "投入重量（kg）", actual.get("input_weight")),
        ("output_weight", "产出重量（kg）", output),
        ("loss", "损耗（kg，自动计算）", loss),
        ("note", "加工备注", actual.get("note")),
    ]), field_group("values", "工艺记录", [(key, labels[key], value) for key, value in values.items()])]
    return {**data, "field_groups": groups}
