"""人工核对的字段独立保留，自动汇总补充空缺并记录字段来源。"""
from copy import deepcopy


VERIFIED_FIELDS = (
    "factory", "furnace", "equipment", "input_spec", "target_spec", "processing_date",
    "before_spec", "before_source", "after_spec", "deformation_percent", "deformation_basis",
)


def has_value(value):
    return value is not None and value != ""


def verified_baseline(ingot, process, number, previous):
    if previous.get("source_document") or previous.get("verified_data"):
        return previous
    # 旧版自动刷新可能已丢掉表头来源，但原件采集记录仍能证明字段来源。
    archived = ingot.captures.filter(process=process, process_pass=number, archived_at__isnull=False)
    captures = [capture for capture in archived if capture.context.get("source_document")]
    if not captures:
        return previous
    candidates = {}
    sources = {}
    for capture in captures:
        for key, value in capture.archived_data.items():
            if has_value(value):
                candidates.setdefault(key, {})[str(value)] = value
                sources.setdefault(key, []).append({
                    "capture_id": str(capture.pk),
                    "evidence": capture.recognized.get("sources", {}).get(key, "原始文件核对记录"),
                })
    values = {}
    for key, items in candidates.items():
        # 多份原件相互冲突时不擅自选值。
        if len(items) == 1:
            values[key] = list(items.values())[0]
    return {
        "source_document": {"documents": [capture.context["source_document"] for capture in captures]},
        "values": values,
        "sources": sources,
        "processing_date": values.get("processed_at") or values.get("measured_at", ""),
    }


def merge_verified_data(generated, previous):
    verified = deepcopy(previous.get("verified_data", {}))
    if not verified and previous.get("source_document"):
        verified = {
            "values": {key: value for key, value in previous.get("values", {}).items() if has_value(value)},
            "fields": {key: previous[key] for key in VERIFIED_FIELDS if has_value(previous.get(key))},
            "sources": deepcopy(previous.get("sources", {})),
            "source_document": deepcopy(previous["source_document"]),
        }
    origins = {}
    for key, value in generated.get("values", {}).items():
        if has_value(value):
            origins[f"values.{key}"] = {
                "kind": "recognition",
                "evidence": generated.get("sources", {}).get(key, []),
            }
    generated["field_origins"] = origins
    if not verified:
        return generated
    conflicts = []
    for group, target in [("values", generated.setdefault("values", {})), ("fields", generated)]:
        for key, value in verified.get(group, {}).items():
            field = f"values.{key}" if group == "values" else key
            if has_value(target.get(key)) and str(target[key]) != str(value):
                conflicts.append({"field": field, "verified_value": value, "recognized_value": target[key]})
            target[key] = value
            origins[field] = {
                "kind": "manual" if field in verified.get("manual_fields", []) else "verified",
                "source_document": verified.get("source_document"),
                "evidence": verified.get("sources", {}).get(key, []),
            }
    for key in verified.get("values", {}):
        if key in verified.get("sources", {}):
            generated.setdefault("sources", {})[key] = verified["sources"][key]
    generated["verified_data"] = verified
    generated["source_document"] = verified.get("source_document")
    generated["conflicts"] = conflicts
    return generated
