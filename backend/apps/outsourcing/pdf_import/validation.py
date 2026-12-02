import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import fitz
from ..orders.entry import text
from ..constants import PROCESSES
from ..validation import fail
from ..processing.drawing import solution_requirements
from .schema import FIELD_LABELS, NUMERIC_FIELDS, PRODUCTION_FIELDS


def read_pdf(upload):
    if not upload or upload.size > 50 * 1024 * 1024 or Path(upload.name).suffix.lower() != ".pdf":
        fail("请上传不超过50MB的PDF质量文件。")
    blob = upload.read()
    upload.seek(0)
    try:
        with fitz.open(stream=blob, filetype="pdf") as document:
            if document.is_encrypted or not document.page_count:
                fail("PDF为空或已加密，请上传可读取的原件。")
            if document.page_count > 100:
                fail("单次最多识别100页，请按订单拆分文件后上传。")
            pages = document.page_count
    except (RuntimeError, ValueError):
        fail("PDF无法读取，请检查原始文件。")
    return blob, pages


def normalize_draft(data, strict=False):
    if not isinstance(data, dict) or not isinstance(data.get("production"), dict):
        fail("识别结果缺少订单结构，请重新识别。")
    for key in ["materials", "operations", "quality_results", "warnings"]:
        if not isinstance(data.get(key, []), list):
            fail("识别结果结构无效，请重新识别。")
        data.setdefault(key, [])
    if len(data["materials"]) > 200 or len(data["operations"]) > 50:
        fail("单次最多录入200项材料和50道工序，请按订单拆分。")
    for result in data["quality_results"]:
        if not isinstance(result, dict) or not isinstance(result.get("label"), str) or not isinstance(result.get("value"), str):
            fail("检验结果格式无效，请重新识别。")
    if any(not isinstance(warning, str) for warning in data["warnings"]):
        fail("识别警告格式无效，请重新识别。")
    for item in data["materials"]:
        if not isinstance(item, dict):
            fail("识别结果中的材料格式无效。")
        for key in ["code", "furnace"]:
            item[key] = item.get(key) or ""
    for key in PRODUCTION_FIELDS:
        data["production"][key] = data["production"].get(key) or ""
    data["batch_code"] = data.get("batch_code") or ""
    for operation in data["operations"]:
        if not isinstance(operation, dict):
            fail("识别结果中的工序格式无效。")
        process = operation.get("process", "")
        if process in PROCESSES.values():
            operation["process"] = next(key for key, label in PROCESSES.items() if label == process)
        if not isinstance(operation.get("records", []), list) or not isinstance(operation.get("requirements", {}), dict):
            fail("识别结果中的工艺履历格式无效。")
        operation.setdefault("records", [])
        operation.setdefault("requirements", {})
        operation["factory"] = operation.get("factory") or ""
        if len(operation["records"]) > 200:
            fail("单道工序的加工记录超过200项，请拆分文件。")
        for record in operation["records"]:
            if not isinstance(record, dict) or not isinstance(record.get("values", {}), dict):
                fail("识别结果中的加工记录格式无效。")
            record.setdefault("values", {})
            record.setdefault("pages", [])
            if not isinstance(record["pages"], list):
                fail("加工记录页码格式无效，请重新识别。")
            for key in ["operator", "note"]:
                record[key] = record.get(key) or ""
            for key in NUMERIC_FIELDS:
                value = record["values"].get(key)
                if value in (None, ""):
                    continue
                match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*(?:℃|°C|C|分钟|min|mm|毫米|kg|千克|根|件|支)?", str(value).strip(), re.I)
                if match:
                    record["values"][key] = match[1]
                elif strict:
                    fail(f"请核对{FIELD_LABELS.get(key, key)}，填写单个数值，不含单位；原件无法确定则留空。")
                else:
                    data["warnings"].append(f"{FIELD_LABELS.get(key, key)}不是单个数值，请对照原件核对。")
    return data


def optional_weight(value, label, required=False):
    if value in (None, "") and not required:
        return None
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0 or number >= Decimal("1000000000") or number != number.quantize(Decimal(".001")):
            raise ValueError
        return number
    except (InvalidOperation, ValueError, TypeError):
        fail(f"{label}须为有效重量（kg），最多三位小数。缺失时请核对原件后补充。")


def document_date(value, label, required=False):
    if not value and not required:
        return None
    try:
        return date.fromisoformat(str(value))
    except (ValueError, TypeError):
        fail(f"请核对并填写{label}，格式为YYYY-MM-DD。")


def validate_entry(data, pages):
    data = normalize_draft(data, strict=True)
    production = data["production"]
    values = {}
    for key, limit in PRODUCTION_FIELDS.items():
        values[key] = text(production, key, {"code": "生产订单号", "customer": "客户", "product": "产品", "material": "材质", "batch": "生产批次"}[key], limit, required=key != "customer")
    values["quantity"] = optional_weight(production.get("quantity"), "订单计划重量", required=True)
    if values["quantity"] <= 0:
        fail("请核对订单计划重量，必须大于0。")
    values["due_date"] = document_date(production.get("due_date"), "计划完成日期", required=True)
    for result in data["quality_results"]:
        page = result.get("page")
        if isinstance(page, str) and page.isdigit():
            page = int(page)
        if type(page) is not int or not 1 <= page <= pages:
            fail("检验结果须填写有效的原件页码。")
        result["page"] = page
    code = text(data, "batch_code", "委外批次号", 60)
    if not data["materials"] or not data["operations"]:
        fail("请核对并补充材料和实际工艺路线，不能使用默认工序代填。")
    materials = {}
    for item in data["materials"]:
        material_code = text(item, "code", "材料编号", 80)
        if material_code in materials:
            fail("材料编号重复，请核对。")
        materials[material_code] = {
            "code": material_code, "furnace": text(item, "furnace", "炉号", 40),
            "initial_weight": optional_weight(item.get("initial_weight"), "出厂重量"),
            "current_weight": optional_weight(item.get("current_weight"), "材料当前实际重量", required=True),
            "produced_date": document_date(item.get("produced_date"), "生产日期"),
        }
    initial = [item["initial_weight"] for item in materials.values()]
    if sum(value for value in initial if value is not None) > values["quantity"]:
        fail("材料出厂重量合计超过计划重量，请核对。")
    operations = []
    record_count = 0
    for sequence, item in enumerate(data["operations"], 1):
        process = item.get("process")
        if not isinstance(process, str) or process not in PROCESSES:
            fail(f"请为第{sequence}道选择系统支持的实际工序。")
        factory = text(item, "factory", f"第{sequence}道加工厂", 120, required=sequence == 1 or bool(item["records"]))
        records = []
        recorded = set()
        for row in item["records"]:
            record_count += 1
            if record_count > 1000:
                fail("单次最多录入1000条加工履历，请按批次拆分文件。")
            material_code = row.get("material_code")
            if not isinstance(material_code, str) or material_code not in materials or material_code in recorded:
                fail(f"第{sequence}道履历的材料编号不存在或重复。")
            recorded.add(material_code)
            page_numbers = row.get("pages")
            if not isinstance(page_numbers, list) or not 1 <= len(page_numbers) <= 20 or any(type(page) is not int or not 1 <= page <= pages for page in page_numbers):
                fail(f"第{sequence}道加工记录须有有效的原件页码。")
            fields = row["values"]
            if len(fields) > 100 or any(not isinstance(key, str) or not isinstance(value, (str, int, float, type(None))) for key, value in fields.items()):
                fail("工艺读数须为文字或数值。")
            for value in fields.values():
                if isinstance(value, float) and not Decimal(str(value)).is_finite():
                    fail("工艺读数不能为无穷或无效数值。")
            records.append({
                "material_code": material_code, "date": document_date(row.get("date"), "实际加工日期", required=True),
                "input_weight": optional_weight(row.get("input_weight"), "工序投入重量"),
                "output_weight": optional_weight(row.get("output_weight"), "工序产出重量"),
                "operator": text(row, "operator", "操作人", 80, required=False),
                "note": text(row, "note", "记录摘要", 500, required=False), "pages": page_numbers, "values": fields,
            })
        requirements = {}
        if process == "annealing":
            requirements = {**dict.fromkeys(["input_spec", "output_spec", "input_section_shape", "output_section_shape"], ""),
                            **solution_requirements(item["requirements"])}
        else:
            for key in ["input_spec", "output_spec", "input_section_shape", "output_section_shape"]:
                value = item["requirements"].get(key) or ""
                if not isinstance(value, str) or len(value) > 500:
                    fail("工序规格要求格式无效。")
                requirements[key] = value
            if any(requirements[key] not in ["", "round", "rectangle"] for key in ["input_section_shape", "output_section_shape"]):
                fail("截面形状须为round（圆形）或rectangle（矩形），无法确定时留空。")
        operations.append({"process": process, "factory": factory, "records": records, "requirements": requirements})
    return values, code, materials, operations
