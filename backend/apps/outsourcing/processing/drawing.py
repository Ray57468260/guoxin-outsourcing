"""工序要求、手持测量照片识别与拉拔记录汇总。"""
import re
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.outsourcing.models import OutsourcingCapture, ProductionOperation, ProcessTrackingRecord
from ..orders.factories import process_factory
from ..reports.payloads import capture_photos
from ..orders.production import operation_payload
from ..validation import fail, identifier, ingot_object
from .prompts import MEASUREMENT_PROMPT
from .provenance import merge_verified_data, verified_baseline


FORMULA_SOURCE = "https://archive.nptel.ac.in/content/storage2/courses/112106153/Module%206/Lecture%202/Module_6_Drawing-Lecture_2_Quiz_Key.pdf"
MEASUREMENT_LABELS = {
    "section_shape": "截面形状", "width_mm": "宽度（mm）", "thickness_mm": "厚度（mm）",
    "diameter_mm": "直径（mm）", "length_mm": "长度（mm）", "measurement_mm": "未确定方向的读数（mm）",
    "quantity": "数量", "quantity_unit": "数量单位", "weight_kg": "成品重量（kg）",
    "measured_at": "测量时间", "surface_quality": "表面质量记录", "material_text": "照片材料/批号",
}
DRAWING_LABELS = {**MEASUREMENT_LABELS, "weight_reading": "称重原始读数", "weight_unit": "称重单位", "weight_basis": "称重口径"}


def positive(value):
    try:
        if isinstance(value, bool):
            return None
        result = Decimal(str(value))
        if result.is_finite() and 0 < result < Decimal("1000000000"):
            return result
    except (InvalidOperation, ValueError, TypeError):
        pass
    return None


def parse_spec(shape, text):
    text = str(text or "").strip().replace(" ", "")
    number = r"(\d+(?:\.\d+)?)"
    pattern = (r"[φΦØø]?" + number) if shape == "round" else number + r"[xX×*]" + number if shape == "rectangle" else None
    match = re.fullmatch(pattern, text) if pattern else None
    if not match:
        return None
    dimensions = [positive(value) for value in match.groups()]
    if any(value is None for value in dimensions):
        return None
    return dimensions


def requirement_shape(requirements, direction):
    return requirements.get(f"{direction}_section_shape", "")


def solution_requirements(data):
    result = {}
    for key, label in [("heating_temperature_c", "加热温度要求"), ("hold_minutes", "保温时间要求")]:
        value = data.get(key)
        if value is None or value == "":
            result[key] = ""
            continue
        if positive(value) is None or len(str(value)) > 30:
            fail(f"{label}须为正数，不含单位。")
        result[key] = str(value).strip()
    cooling = data.get("cooling_method")
    if cooling not in [None, "", "淬水", "空冷"]:
        fail("冷却方式要求请选择淬水或空冷，未配置可留空。")
    result["cooling_method"] = cooling or ""
    return result


def validate_requirements(data, process=""):
    if not isinstance(data, dict):
        fail("工序要求必须为对象。")
    if process == "annealing":
        # 固溶不配置尺寸，也不沿用旧表单残留的截面要求。
        data = {**data, **dict.fromkeys([
            "input_section_shape", "output_section_shape", "input_spec", "output_spec",
        ], "")}
    result = {}
    for key, limit in {"input_section_shape": 20, "output_section_shape": 20,
                       "input_spec": 80, "output_spec": 80, "quantity": 30,
                       "quantity_unit": 10, "equipment": 120, "surface_requirement": 200}.items():
        value = data.get(key, "")
        if value is None:
            value = ""
        if isinstance(value, bool) or not isinstance(value, (str, int, float)) or len(str(value).strip()) > limit:
            fail("工序要求格式无效或文字过长。")
        result[key] = str(value).strip()
    for key in ["input_section_shape", "output_section_shape"]:
        if result[key] not in ["", "rectangle", "round"]:
            fail("请选择实心矩形或实心圆形截面。")
    for direction, label in [("input", "输入"), ("output", "目标输出")]:
        shape = requirement_shape(result, direction)
        spec = result[f"{direction}_spec"]
        if spec and not shape:
            fail(f"请选择{label}截面形状。")
        if spec and not parse_spec(shape, spec):
            fail(f"{label}规格与截面形状不符。规格单位为 mm：矩形填写宽×厚（如30×36），圆形填写直径（如Φ30）。")
    if result["quantity_unit"] not in ["", "根", "件", "支", "米", "kg"]:
        fail("请选择有效的数量单位。")
    quantity = positive(result["quantity"]) if result["quantity"] else None
    if result["quantity"] and (quantity is None or not result["quantity_unit"] or
                              (result["quantity_unit"] in ["根", "件", "支"] and quantity != quantity.to_integral_value())):
        fail("请填写有效的数量和单位，根、件、支必须为正整数。")
    if process == "annealing":
        result.update(solution_requirements(data))
    return result


def update_requirements(pk, data):
    operation = ProductionOperation.objects.filter(pk=identifier(pk)).first()
    if not operation:
        fail("工序不存在。")
    operation.requirements = validate_requirements(data, operation.process)
    operation.save(update_fields=["requirements"])
    return operation_payload(operation)


def archive_measurement(capture, recognized):
    fields = recognized["fields"]
    normalized = dict(fields)
    warnings = list(recognized.get("warnings", []))
    uncertain = set(recognized.get("uncertain_fields", []))
    drawing = recognized.get("prompt_id") == "processing-drawing"
    if drawing:
        sources = recognized.get("sources", {})
        for key in ["width_mm", "thickness_mm", "diameter_mm", "length_mm", "measurement_mm", "quantity", "surface_quality"]:
            if fields.get(key) and not sources.get(key):
                uncertain.add(key)
        reading = positive(fields.get("weight_reading"))
        unit = str(fields.get("weight_unit", "")).lower()
        factors = {"kg": Decimal(1), "t": Decimal(1000), "g": Decimal("0.001")}
        reliable = reading and unit in factors and sources.get("weight_reading") and sources.get("weight_unit") and not uncertain.intersection(["weight_reading", "weight_unit", "weight_kg"])
        fields = {**fields, "weight_kg": format((reading * factors[unit]).normalize(), "f") if reliable else ""}
        normalized["weight_basis"] = fields.get("weight_basis") if fields.get("weight_basis") in ["net", "gross"] and sources.get("weight_basis") else "unknown"
        if reliable:
            recognized = {**recognized, "sources": {**sources, "weight_kg": f"{sources['weight_reading']}；{sources['weight_unit']}，换算为kg"}}
            if normalized["weight_basis"] != "net":
                warnings.append("重量按秤显示值记录，净重未明确；未扣除包装或吊具")
        elif reading:
            warnings.append("重量单位、小数点或来源不清，未记录重量，请补拍仪表近照")
    for key in ["width_mm", "thickness_mm", "diameter_mm", "length_mm", "measurement_mm", "quantity", "weight_kg"]:
        value = positive(fields.get(key))
        if key in uncertain or (fields.get(key) and value is None):
            warnings.append(f"{MEASUREMENT_LABELS[key]}读数不确定或无效，未作为实测值")
            value = None
        normalized[key] = format(value.normalize(), "f") if value is not None else ""
    for key in uncertain:
        if key in normalized:
            normalized[key] = ""
    if normalized.get("section_shape") not in ["round", "rectangle"]:
        normalized["section_shape"] = ""
    unit = normalized.get("quantity_unit")
    quantity = positive(normalized.get("quantity"))
    if quantity and (unit not in ["根", "件", "支", "米", "kg"] or (unit in ["根", "件", "支"] and quantity != quantity.to_integral_value())):
        normalized["quantity"] = ""
        warnings.append("数量单位不清或件数非整数，未记录数量")
    if normalized.get("measured_at"):
        try:
            stamp = parse_datetime(normalized["measured_at"])
        except ValueError:
            stamp = None
        if stamp:
            if timezone.is_naive(stamp):
                stamp = timezone.make_aware(stamp)
            normalized["measured_at"] = timezone.localtime(stamp).isoformat(timespec="seconds")
        else:
            normalized["measured_at"] = ""
            warnings.append("照片测量时间不完整，上传时间单独保留")
    recognized = {**recognized, "warnings": list(dict.fromkeys(warnings))}
    issues = list(recognized.get("quality", {}).get("issues", []))
    requirements = capture.context.get("requirements", {})
    if not any(normalized.get(key) for key in ["width_mm", "thickness_mm", "diameter_mm", "length_mm", "measurement_mm", "quantity", "weight_kg"] + (["surface_quality"] if drawing else [])):
        issues.append("没有识别到可靠的尺寸、数量或重量，请拍清工件端点与尺子刻度/仪表读数")
    output_shape = requirement_shape(requirements, "output")
    target = parse_spec(output_shape, requirements.get("output_spec"))
    measured = actual_spec(normalized, output_shape)
    if target and measured and (measured["shape"] != output_shape or [Decimal(value) for value in measured["dimensions"]] != target):
        issues.append("实测规格与工序目标不同，请核对测量位置并重新拍照")
    if target:
        keys = ["diameter_mm"] if output_shape == "round" else ["width_mm", "thickness_mm"]
        if any(normalized.get(key) and Decimal(normalized[key]) != dimension for key, dimension in zip(keys, target)):
            issues.append("已识别的尺寸与工序目标不同，请核对测量位置并重新拍照")
    if requirements.get("quantity") and normalized.get("quantity") and (normalized.get("quantity_unit") != requirements.get("quantity_unit") or Decimal(normalized["quantity"]) != Decimal(requirements["quantity"])):
        issues.append("数量未识别或与工序要求不一致，请补拍整批数量标识")
    if issues or recognized.get("quality", {}).get("acceptable") is False:
        return reject_capture(capture, recognized, issues)
    OutsourcingCapture.objects.filter(pk=capture.pk, archived_at__isnull=True).update(
        recognized=recognized, recognition_status="accepted", archived_data=normalized, archived_at=timezone.now(), archived_by="DeepSeek 自动识别")
    capture.refresh_from_db()
    return capture


def reject_capture(capture, recognized, issues):
    quality = recognized.get("quality", {})
    recognized = {**recognized, "quality": {"acceptable": False, "issues": list(dict.fromkeys(issues)) or ["图片不清晰或不符合本工序要求"],
                                           "retake_hint": quality.get("retake_hint") or "请补拍清晰照片后重新上传，可一次选择多张。"}}
    OutsourcingCapture.objects.filter(pk=capture.pk, archived_at__isnull=True).update(recognized=recognized, recognition_status="rejected", archived_data={})
    capture.refresh_from_db()
    return capture


def merge_measurements(captures):
    values, sources = {"_conflicts": []}, {}
    for key in DRAWING_LABELS:
        candidates = {}
        for capture in captures:
            if key == "weight_basis" and not capture.archived_data.get("weight_kg"):
                continue
            value = capture.archived_data.get(key)
            if value not in [None, ""]:
                # 不累加不同照片中的相同数量或重量，避免同一批重复拍照翻倍。
                candidates.setdefault(str(value), []).append(str(capture.pk))
        values[key] = next(iter(candidates)) if len(candidates) == 1 else ""
        sources[key] = list(candidates.values())[0] if len(candidates) == 1 else []
        if len(candidates) > 1:
            values["_conflicts"].append(key)
    # 同一字段冲突不得被其他方向/计划值补成有效实测规格。
    return values, sources


def actual_spec(values, required_shape=""):
    if "section_shape" in values.get("_conflicts", []):
        return None
    shape = values.get("section_shape") or required_shape
    keys = ["diameter_mm"] if shape == "round" else ["width_mm", "thickness_mm"] if shape == "rectangle" else []
    dimensions = [positive(values.get(key)) for key in keys]
    if not dimensions or any(value is None for value in dimensions):
        return None
    return {"shape": shape, "dimensions": [str(value) for value in dimensions],
            "text": ("Φ" if shape == "round" else "") + "×".join(str(value) for value in dimensions)}


def deformation(before, after):
    if not before or not after or before["shape"] != after["shape"]:
        return None
    dims_before = [Decimal(item) for item in before["dimensions"]]
    dims_after = [Decimal(item) for item in after["dimensions"]]
    # 圆形面积中的 pi/4 在比值中约去；矩形为宽×厚。
    area_before = dims_before[0] ** 2 if before["shape"] == "round" else dims_before[0] * dims_before[1]
    area_after = dims_after[0] ** 2 if after["shape"] == "round" else dims_after[0] * dims_after[1]
    if area_after > area_before:
        return None
    return str(((1 - area_after / area_before) * 100).quantize(Decimal("0.01")))


def build_report(ingot_id, operation_id=None, process_pass=None):
    ingot = ingot_object(ingot_id)
    if process_pass is not None:
        from .passes import selection, pass_payload
        operation, number = selection(ingot, "cold-drawing", process_pass)
        captures = list(ingot.captures.filter(process="cold-drawing", process_pass=number, mode="measurement", archived_at__isnull=False).prefetch_related("extra_images").order_by("created_at"))
        previous = list(ingot.captures.filter(process="cold-drawing", process_pass=number - 1, mode="measurement", archived_at__isnull=False).order_by("created_at"))
        operation_data = {**pass_payload("cold-drawing", number), "sequence": number, "id": str(operation.pk) if operation else None}
        actual_before_source = "前一次拉拔照片实测"
    else:
        operation = ProductionOperation.objects.filter(pk=identifier(operation_id), production_order_id=ingot.order.production_order_id, process="cold-drawing").first()
        if not operation:
            fail("该材料没有对应的拉拔工序。")
        captures = list(ingot.captures.filter(operation=operation, mode="measurement", archived_at__isnull=False).prefetch_related("extra_images").order_by("created_at"))
        previous = list(ingot.captures.filter(operation__sequence=operation.sequence - 1, mode="measurement", archived_at__isnull=False).order_by("created_at"))
        operation_data = operation_payload(operation)
        actual_before_source = "前一道工序照片实测"
    all_captures = list(ingot.captures.filter(process="cold-drawing", process_pass=number, mode="measurement").prefetch_related("extra_images").order_by("created_at")) if process_pass is not None else captures
    context = all_captures[0].context if all_captures else {}
    basic = context.get("drawing_basic", {})
    # 有工序路线时取紧邻前道，避免把跨工序的前一次拉拔当作拉拔前规格。
    if operation:
        prior = ingot.order.production_order.operations.filter(sequence__lt=operation.sequence).order_by("-sequence").first()
        if prior:
            previous = list(ingot.captures.filter(operation=prior, archived_at__isnull=False).order_by("created_at"))
            actual_before_source = "前一道工序照片实测"
    requirements = context.get("requirements", {}) if process_pass is not None and all_captures else captures[-1].context.get("requirements", {}) if captures else operation.requirements if operation else {}
    values, sources = merge_measurements(captures)
    previous_values, previous_sources = merge_measurements(previous_dimensions(previous))
    previous_requirements = previous[-1].context.get("requirements", {}) if previous else {}
    before = actual_spec(previous_values, requirement_shape(previous_requirements, "output"))
    before_source = actual_before_source if before else "未记录"
    # 已有前道照片但读数冲突/不全时，不使用计划值盖住问题。
    if not before and not previous:
        input_shape = requirement_shape(requirements, "input")
        dimensions = parse_spec(input_shape, requirements.get("input_spec"))
        if dimensions:
            before = {"shape": input_shape, "dimensions": [str(value) for value in dimensions], "text": requirements["input_spec"]}
            before_source = "工艺输入要求（非前道实测）"
    output_shape = requirement_shape(requirements, "output")
    after = actual_spec(values, output_shape)
    reduction = deformation(before, after)
    reference_reduction = None
    if reduction is not None and before_source != actual_before_source and process_pass is not None:
        reference_reduction, reduction = reduction, None
    photos = []
    for capture in all_captures:
        for key, url in capture_photos(capture).items():
            photos.append({"id": f"{capture.pk}:{key}", "session_id": str(capture.session_id or capture.pk), "url": url,
                           "uploaded_at": capture.created_at.isoformat(), "status": "accepted" if capture.archived_at else capture.recognition_status})
    missing = []
    if not after:
        missing.append("拉拔后成品规格")
    if not values.get("weight_kg"):
        missing.append("拉拔后成品重量")
    if reduction is None:
        missing.append("前后实测规格及变形量")
    if requirements.get("quantity") and not values.get("quantity"):
        missing.append("实际数量")
    return {"title": "工艺记录表", "company": "国芯超高纯（江苏）材料有限公司",
            "form_code": "GXCGC-LB-JL001 A/1", "ingot_id": str(ingot.pk), "material_code": basic.get("material_code", ingot.code),
            "outsourcing_order": basic.get("order_code", ingot.order.code),
            "production_order": ingot.order.production_order.code if ingot.order.production_order_id else "", "operation": operation_data,
            "factory": context.get("factory", process_factory(ingot, operation.sequence) if operation else ingot.factory),
            "furnace": context.get("furnace", ingot.furnace), "material": ingot.order.material,
            "processing_date": basic.get("processing_date") or values.get("measured_at", ""), "requirements": requirements, "values": values, "sources": sources,
            "before_spec": before["text"] if before else "", "before_source": before_source,
            "after_spec": after["text"] if after else "", "deformation_percent": reduction,
            "reference_deformation_percent": reference_reduction, "before_sources": previous_sources, "status": "incomplete" if missing else "recorded", "missing_fields": missing, "deformation_basis": before_source, "formula": "断面缩减率 = (A₀ − A₁) / A₀ × 100%", "formula_source": FORMULA_SOURCE,
            "photo_count": len(photos), "session_count": len(all_captures),
            "photos": photos,
            "generated_at": timezone.now().isoformat(), "is_demo": ingot.order.is_demo}



def previous_dimensions(captures):
    """把热加工的完整实测规格转为截面尺寸，禁止将要求值替代实测。"""
    result = []
    for capture in captures:
        values = dict(capture.archived_data)
        spec = values.get("product_spec_mm", "")
        if spec:
            parts = spec.replace("φ", "Φ").replace("Ø", "Φ").split("×")
            shape = "round" if spec.startswith(("Φ", "φ", "Ø")) else "rectangle"
            cross_section = parts[0] if shape == "round" else "×".join(parts[:2])
            dimensions = parse_spec(shape, cross_section)
            if dimensions:
                keys = ["diameter_mm"] if shape == "round" else ["width_mm", "thickness_mm"]
                values.update({"section_shape": shape, **dict(zip(keys, [str(value) for value in dimensions]))})
        result.append(SimpleNamespace(pk=capture.pk, archived_data=values))
    return result


@transaction.atomic
def refresh_drawing_records(capture):
    # 前道补拍也更新既有拉拔表的变形量，不能遗留旧的计算结果。
    numbers = list(OutsourcingCapture.objects.filter(ingot_id=capture.ingot_id, process="cold-drawing", process_pass__gt=0).values_list("process_pass", flat=True).distinct())
    for number in numbers:
        data = build_report(capture.ingot_id, process_pass=number)
        previous = ProcessTrackingRecord.objects.filter(process="cold-drawing", ingot_id=capture.ingot_id, process_pass=number).first()
        baseline = verified_baseline(ingot_object(capture.ingot_id), "cold-drawing", number, previous.data if previous else {})
        data = merge_verified_data(data, baseline)
        missing = []
        if not data.get("after_spec"):
            missing.append("拉拔后成品规格")
        if not data["values"].get("weight_kg"):
            missing.append("拉拔后成品重量")
        if data.get("deformation_percent") is None:
            missing.append("前后实测规格及变形量")
        if data.get("requirements", {}).get("quantity") and not data["values"].get("quantity"):
            missing.append("实际数量")
        data["missing_fields"] = missing
        data["status"] = "incomplete" if missing else "recorded"
        ProcessTrackingRecord.objects.update_or_create(process="cold-drawing", ingot_id=capture.ingot_id, process_pass=number, defaults={"data": data})


def report(ingot_id, operation_id=None, process_pass=None):
    from .lots import enrich_report
    from .passes import sequence_for_pass
    from ..reports.fields import with_record_fields
    if process_pass is None:
        # 保留旧的按工序查询接口及实时汇总行为。
        data = build_report(ingot_id, operation_id=operation_id)
        ingot = ingot_object(ingot_id)
        number = ProductionOperation.objects.get(pk=operation_id).sequence if operation_id else sequence_for_pass(ingot.order.steps, "cold-drawing", 1)
        data = with_record_fields(enrich_report(data, ingot, number), ingot, number)
        return {**data, "title": "工艺记录表", "saved": False}
    from .passes import selection
    ingot = ingot_object(ingot_id)
    _, number = selection(ingot, "cold-drawing", process_pass)
    record = ProcessTrackingRecord.objects.filter(process="cold-drawing", ingot=ingot, process_pass=number).first()
    data = record.data if record else build_report(ingot_id, process_pass=number)
    sequence = sequence_for_pass(ingot.order.steps, "cold-drawing", number)
    data = with_record_fields(enrich_report(data, ingot, sequence), ingot, sequence)
    return {**data, "title": "工艺记录表", "saved": bool(record), "record_id": str(record.pk) if record else None, "updated_at": record.updated_at.isoformat() if record else ""}
