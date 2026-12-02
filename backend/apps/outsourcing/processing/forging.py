"""锻造照片自动归档及按材料、加工次数落库的工艺记录表。"""
import re
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.outsourcing.models import ProcessTrackingRecord, OutsourcingCapture
from .drawing import positive, reject_capture, requirement_shape
from ..orders.factories import process_factory
from ..reports.payloads import capture_photos
from ..validation import fail, ingot_object
from .passes import pass_number, selection
from .provenance import merge_verified_data, verified_baseline


FORGING_LABELS = {
    "hold_temperature_c": "保温温度（℃）", "hold_minutes": "保温时间（分钟）",
    "hold_start": "保温开始时间", "hold_end": "保温结束时间", "product_spec_mm": "锻后成品规格（mm）",
    "weight_reading": "称重原始读数", "weight_unit": "原始重量单位", "weight_basis": "称重口径",
    "processed_at": "加工日期", "initial_temperature_c": "初锻温度（℃）", "final_temperature_c": "终锻温度（℃）",
    "surface_quality": "锻后表面质量", "quantity": "数量", "quantity_unit": "数量单位", "material_text": "照片材料/批号",
}
REPORT_LABELS = {**FORGING_LABELS, "weight_kg": "锻后成品重量（kg）"}
REQUIRED_FIELDS = ["hold_temperature_c", "hold_minutes", "product_spec_mm", "weight_kg"]
ANNEALING_LABELS = {key: label.replace("锻后", "固溶后") for key, label in FORGING_LABELS.items()
                    if key not in ["hold_temperature_c", "product_spec_mm", "initial_temperature_c", "final_temperature_c"]}
ANNEALING_LABELS.update({"heating_temperature_c": "加热温度（℃）", "cooling_method": "冷却方式"})


def required_fields(process):
    return ["heating_temperature_c", "hold_minutes", "weight_kg"] if process == "annealing" else REQUIRED_FIELDS


def process_config(process="forging"):
    if process == "annealing":
        return {"name": "固溶", "after": "固溶后", "action": "冷却", "initial": "", "final": "",
                "form_code": "GXCGC-GR-JL001  A/1", "basic_key": "solution_treatment_basic"}
    if process not in ["forging", "hot-rolling"]:
        fail("不支持的工艺记录表。")
    rolling = process == "hot-rolling"
    return {"name": "热轧" if rolling else "锻造", "after": "轧后" if rolling else "锻后",
            "action": "轧制" if rolling else "锻造", "initial": "初轧温度" if rolling else "初锻温度",
            "final": "终轧温度" if rolling else "终锻温度",
            "form_code": "GXCGC-RZ-JL001  A/1" if rolling else "",
            "basic_key": "hot_rolling_basic" if rolling else "forging_basic"}


def field_labels(process="forging"):
    if process == "annealing":
        return {**ANNEALING_LABELS, "weight_kg": "固溶后成品重量（kg）"}
    return {key: label.replace("锻后", "轧后").replace("初锻", "初轧").replace("终锻", "终轧")
            if process == "hot-rolling" else label for key, label in REPORT_LABELS.items()}



def date_time(value):
    try:
        stamp = parse_datetime(value) if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[+-]\d{2}:\d{2}|Z)?", value or "") else None
        return timezone.make_aware(stamp) if stamp and timezone.is_naive(stamp) else stamp
    except ValueError:
        return None


def archive_forging(capture, recognized):
    labels = field_labels(capture.process)
    after = process_config(capture.process)["after"]
    fields, sources = recognized["fields"], recognized.get("sources", {})
    values = {key: "" if key in recognized.get("uncertain_fields", []) else fields.get(key, "") for key in {**FORGING_LABELS, **ANNEALING_LABELS}}
    warnings = list(recognized.get("warnings", []))
    issues = list(recognized.get("quality", {}).get("issues", []))
    for key in ["hold_temperature_c", "heating_temperature_c", "hold_minutes", "initial_temperature_c", "final_temperature_c", "quantity", "weight_reading"]:
        number = positive(values[key])
        if key.endswith("temperature_c") and number and number > 3000:
            number = None
        if values[key] and number is None:
            warnings.append(f"{labels.get(key, key)}无效，未录入")
        values[key] = format(number.normalize(), "f") if number is not None else ""
    # 不允许将已有光标/峰值等字段偷换为保温数据。
    for key, forbidden in [("hold_temperature_c", r"光标|Y轴|瞬时|峰值|设定"), ("heating_temperature_c", r"光标|Y轴|瞬时|峰值|设定"), ("hold_minutes", r"查询|整条曲线|升温")]:
        if values[key] and (not sources.get(key) or re.search(forbidden, sources[key], re.I)):
            values[key] = ""
            warnings.append(f"{labels.get(key, key)}缺少明确的实际工艺记录来源，未录入")
    start, end = date_time(values["hold_start"]), date_time(values["hold_end"])
    values["hold_start"] = start.isoformat() if start else ""
    values["hold_end"] = end.isoformat() if end else ""
    if start and end:
        if not sources.get("hold_start") or not sources.get("hold_end") or any(re.search(r"查询|曲线范围|升温", sources.get(key, "")) for key in ["hold_start", "hold_end"]):
            values["hold_start"] = values["hold_end"] = ""
            warnings.append("保温起止时间缺少明确阶段来源，未计算时长")
        elif end <= start:
            issues.append("保温结束时间不晚于开始时间，请核对保温记录后补拍")
        else:
            minutes = Decimal(str((end - start).total_seconds())) / 60
            if values["hold_minutes"] and abs(Decimal(values["hold_minutes"]) - minutes) > Decimal("0.01"):
                issues.append("保温时长与保温起止时间不一致，请补拍同一加工阶段的记录")
            else:
                values["hold_minutes"] = format(minutes.quantize(Decimal("0.01")).normalize(), "f")
                sources = {**sources, "hold_minutes": f"按明确保温起止时间计算：{sources['hold_start']}；{sources['hold_end']}"}
    spec = values["product_spec_mm"].replace(" ", "").replace("mm", "").replace("毫米", "").replace("x", "×").replace("X", "×").replace("*", "×").replace("φ", "Φ").replace("Ø", "Φ")
    if spec and (not re.fullmatch(r"(?:Φ\d+(?:\.\d+)?(?:×\d+(?:\.\d+)?)?|\d+(?:\.\d+)?(?:×\d+(?:\.\d+)?){1,2})", spec) or not sources.get("product_spec_mm") or any(positive(number) is None for number in re.findall(r"\d+(?:\.\d+)?", spec))):
        spec = ""
        warnings.append(f"{after}实测规格不完整或缺少来源，未使用计划规格补值")
    if spec:
        spec = re.sub(r"\d+(?:\.\d+)?", lambda match: format(Decimal(match[0]).normalize(), "f"), spec)
    values["product_spec_mm"] = spec
    factors = {"kg": Decimal(1), "t": Decimal(1000), "g": Decimal("0.001")}
    unit = values["weight_unit"].lower()
    reading = positive(values["weight_reading"])
    values["weight_kg"] = format((reading * factors[unit]).normalize(), "f") if reading and unit in factors and sources.get("weight_reading") and sources.get("weight_unit") else ""
    if values["weight_kg"]:
        sources = {**sources, "weight_kg": f"{sources['weight_reading']}；{sources['weight_unit']}，换算为kg"}
    if reading and not values["weight_kg"]:
        warnings.append("秤读数的单位或来源不清，未默认使用kg；请补拍显示屏单位和小数点")
    values["weight_basis"] = values["weight_basis"] if values["weight_basis"] in ["net", "gross"] else "unknown"
    if values["weight_kg"] and values["weight_basis"] != "net":
        warnings.append("重量按秤显示值记录，净重未明确；未扣除包装或吊具重量")
    try:
        date = parse_date(values["processed_at"]) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", values["processed_at"]) else None
    except ValueError:
        date = None
    stamp = date_time(values["processed_at"])
    values["processed_at"] = str(date) if date else stamp.isoformat() if stamp else ""
    requirements = capture.context.get("requirements", {})
    target = requirements.get("output_spec", "").replace("x", "×").replace("X", "×").replace(" ", "").replace("φ", "Φ")
    if capture.process != "annealing" and target and spec:
        actual_dims = re.findall(r"\d+(?:\.\d+)?", spec)
        target_dims = re.findall(r"\d+(?:\.\d+)?", target)
        target_round = requirement_shape(requirements, "output") == "round"
        if spec.startswith("Φ") != target_round or [Decimal(v) for v in actual_dims[:len(target_dims)]] != [Decimal(v) for v in target_dims]:
            issues.append(f"{after}实测规格与配置要求不一致，请核对测量照片")
    if capture.process == "annealing":
        if values["cooling_method"] not in ["淬水", "空冷"] or not sources.get("cooling_method"):
            if values["cooling_method"]:
                warnings.append("冷却方式不明确，未自动选择淬水或空冷")
            values["cooling_method"] = ""
        if values["surface_quality"] and not sources.get("surface_quality"):
            values["surface_quality"] = ""
    usable = required_fields(capture.process) + (["cooling_method", "surface_quality"] if capture.process == "annealing" else [])
    if not any(values.get(key) for key in usable):
        issues.append("未识别到可靠的固溶工艺数据或重量，请补拍对应记录及单位" if capture.process == "annealing" else f"未识别到可靠的保温数据、{after}规格或重量，请补拍对应读数及单位")
    if capture.process == "annealing":
        values = {key: value for key, value in values.items() if key in labels}
    recognized = {**recognized, "sources": sources, "warnings": list(dict.fromkeys(warnings))}
    if issues or recognized.get("quality", {}).get("acceptable") is False:
        return reject_capture(capture, recognized, issues)
    OutsourcingCapture.objects.filter(pk=capture.pk, archived_at__isnull=True).update(
        recognized=recognized, recognition_status="accepted", archived_data=values, archived_at=timezone.now(), archived_by="DeepSeek 自动识别")
    capture.refresh_from_db()
    return capture


def build_report(ingot, number, process="forging"):
    config, labels = process_config(process), field_labels(process)
    captures = list(ingot.captures.filter(process=process, process_pass=number).select_related("operation").prefetch_related("extra_images").order_by("created_at", "id"))
    accepted = [capture for capture in captures if capture.archived_at]
    values, sources = {}, {}
    for key in labels:
        candidates = {}
        for capture in accepted:
            if key == "weight_basis" and not capture.archived_data.get("weight_kg"):
                continue
            value = capture.archived_data.get(key)
            if value not in [None, ""]:
                candidates.setdefault(str(value), []).append({"capture_id": str(capture.pk), "session_id": str(capture.session_id or capture.pk), "evidence": capture.recognized.get("sources", {}).get(key, "")})
        values[key] = next(iter(candidates)) if len(candidates) == 1 else ""
        sources[key] = next(iter(candidates.values())) if len(candidates) == 1 else []
    # 老截图只有光标温度和查询时间，不能迁移成保温字段。
    missing = [labels[key] for key in required_fields(process) if not values.get(key)]
    if captures:
        context = captures[0].context
    else:
        operation, _ = selection(ingot, process, number)
        factory = process_factory(ingot, operation.sequence) if operation else ingot.factory
        context = {"requirements": operation.requirements if operation else {}, "factory": factory}
    requirements = context.get("requirements", {})
    basic = context.get(config["basic_key"], {})
    processing_date = values.get("processed_at") or basic.get("processing_date", "")
    photos = []
    for capture in captures:
        urls = capture_photos(capture).values()
        photos.extend({"url": url, "capture_id": str(capture.pk), "session_id": str(capture.session_id or capture.pk), "status": "accepted" if capture.archived_at else capture.recognition_status} for url in urls)
    return {"title": "工艺记录表", "process_name": config["name"], "after_label": config["after"], "action_label": config["action"], "initial_label": config["initial"], "final_label": config["final"], "company": "国芯超高纯（江苏）材料有限公司", "form_code": config["form_code"],
            "ingot_id": str(ingot.pk), "material_code": basic.get("material_code", ingot.code),
            "outsourcing_order": basic.get("order_code", ingot.order.code), "process_pass": number,
            "factory": context.get("factory", ""), "furnace": context.get("furnace", ingot.furnace),
            "equipment": requirements.get("equipment", ""), "input_spec": "" if process == "annealing" else requirements.get("input_spec", ""),
            "target_spec": "" if process == "annealing" else requirements.get("output_spec", ""), "processing_date": processing_date,
            "values": values, "sources": sources, "missing_fields": missing,
            "status": "incomplete" if missing else "recorded", "photo_count": len(photos), "session_count": len(captures),
            "photos": photos, "first_uploaded_at": captures[0].created_at.isoformat() if captures else "", "is_demo": ingot.order.is_demo}


@transaction.atomic
def refresh_record(capture):
    from .drawing import refresh_drawing_records
    refresh_drawing_records(capture)
    if capture.process not in ["forging", "hot-rolling", "annealing"] or not capture.process_pass:
        return capture
    ingot = ingot_object(capture.ingot_id)
    data = build_report(ingot, capture.process_pass, capture.process)
    previous = ProcessTrackingRecord.objects.filter(process=capture.process, ingot=ingot, process_pass=capture.process_pass).first()
    baseline = verified_baseline(ingot, capture.process, capture.process_pass, previous.data if previous else {})
    data = merge_verified_data(data, baseline)
    labels = field_labels(capture.process)
    data["missing_fields"] = [labels[key] for key in required_fields(capture.process) if not data["values"].get(key)]
    data["status"] = "incomplete" if data["missing_fields"] else "recorded"
    ProcessTrackingRecord.objects.update_or_create(process=capture.process, ingot=ingot, process_pass=capture.process_pass, defaults={"data": data})
    return capture


def report(ingot_id, number, process="forging"):
    ingot, number = ingot_object(ingot_id), pass_number(number)
    record = ProcessTrackingRecord.objects.filter(process=process, ingot=ingot, process_pass=number).first()
    data = record.data if record else build_report(ingot, number, process)
    from .lots import enrich_report
    from .passes import sequence_for_pass
    from ..reports.fields import with_record_fields
    sequence = sequence_for_pass(ingot.order.steps, process, number)
    data = with_record_fields(enrich_report(data, ingot, sequence), ingot, sequence)
    if process == "annealing":
        operation, _ = selection(ingot, process, number)
        data = {**data, "current_requirements": operation.requirements if operation else {}}
    config = process_config(process)
    return {**data, "title": "工艺记录表", "process_name": config["name"], "after_label": config["after"], "action_label": config["action"], "initial_label": config["initial"], "final_label": config["final"], "saved": bool(record), "record_id": str(record.pk) if record else None, "updated_at": record.updated_at.isoformat() if record else ""}
