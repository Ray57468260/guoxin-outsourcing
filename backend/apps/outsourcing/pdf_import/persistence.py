import hashlib
import uuid
from datetime import datetime, time
import fitz
from django.core import signing
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from common.pdf import PDF_IMAGE_SCALE, PDF_IMAGE_MAX_SIDE
from apps.outsourcing.models import (PdfImportJob, OutsourcingCapture, OutsourcingCaptureImage,
    OutsourcingIngot, OutsourcingOrder, OutsourcingRecord, ProductionOperation, ProductionOrder)
from ..processing.drawing import actual_spec
from ..processing.forging import refresh_record
from ..orders.factories import bind_process_factory
from ..constants import PROCESSES
from ..processing.route_status import complete_recorded_linear_route
from ..validation import fail
from .schema import SALT
from .validation import read_pdf, validate_entry


def save_record(ingot, operation, factory, row, number, blob, provenance, saved):
    source = {key: provenance[key] for key in ["filename", "sha256", "model"]}
    source.update({"pages": row["pages"], "reviewed": True})
    fields = {key: value for key, value in row["values"].items() if value not in (None, "")}
    if operation.process in ["forging", "hot-rolling"] and not fields.get("product_spec_mm"):
        section = actual_spec(fields)
        if section:
            fields["product_spec_mm"] = section["text"]
    fields["processed_at"] = row["date"].isoformat()
    if row["output_weight"] is not None:
        fields["weight_kg"] = str(row["output_weight"])
    capture = OutsourcingCapture(
        ingot=ingot, operation=operation, process=operation.process, process_pass=number,
        version=ingot.version, mode="screenshot" if operation.process in ["forging", "hot-rolling", "annealing"] else "measurement",
        fingerprint=uuid.uuid4().hex, recognition_status="accepted", archived_data=fields,
        archived_at=timezone.now(), archived_by="PDF识别后人工核对",
        context={"source_document": source, "factory": factory,
                 "furnace": ingot.furnace, "requirements": operation.requirements},
        recognized={"fields": fields, "sources": {key: f"PDF第{','.join(map(str, row['pages']))}页，人工核对" for key in fields}},
    )
    with fitz.open(stream=blob, filetype="pdf") as document:
        for index, page in enumerate(dict.fromkeys(row["pages"]), 1):
            source_page = document[page - 1]
            scale = min(PDF_IMAGE_SCALE, PDF_IMAGE_MAX_SIDE / max(1, source_page.rect.width, source_page.rect.height))
            jpeg = source_page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes("jpeg")
            if index == 1:
                capture.photo.save("source.jpg", ContentFile(jpeg), save=False)
                saved.append(capture.photo)
                capture.save()
            else:
                image = OutsourcingCaptureImage(capture=capture, position=index)
                image.file.save("source.jpg", ContentFile(jpeg), save=False)
                saved.append(image.file)
                image.save()
    OutsourcingRecord.objects.create(
        ingot=ingot, capture=capture, operation=operation, sequence=operation.sequence,
        process=operation.process, factory=factory, request_id=uuid.uuid4(),
        input_weight=row["input_weight"], output_weight=row["output_weight"], operator=row["operator"],
        note=row["note"], performed_at=timezone.make_aware(datetime.combine(row["date"], time.min)),
    )
    return capture


def confirm(data, upload, entry_job=None):
    try:
        provenance = signing.loads(str(data.get("token", "")), salt=SALT, max_age=7200)
    except signing.BadSignature:
        fail("识别结果已过期或无效，请重新上传识别。")
    blob, _ = read_pdf(upload)
    return import_draft(data.get("draft"), blob, provenance, entry_job)


def import_draft(draft, blob, provenance, entry_job=None):
    if provenance["sha256"] != hashlib.sha256(blob).hexdigest():
        fail("原始文件已变化，请重新识别。")
    pages = provenance["page_count"]
    values, code, materials, operations = validate_entry(draft, pages)
    if ProductionOrder.objects.filter(code=values["code"]).exists() or OutsourcingOrder.objects.filter(code=code).exists():
        fail("生产订单或委外批次已存在，请核对编号，不能覆盖已有履历。")
    if OutsourcingIngot.objects.filter(code__in=materials).exists():
        fail("材料编号已存在，请核对，不能覆盖已有材料。")
    saved = []
    try:
        with transaction.atomic():
            if entry_job and not PdfImportJob.objects.filter(pk=entry_job.pk, state="ready").update(state="importing"):
                fail("这次识别正在录入或已经录入，请刷新查看。")
            production = ProductionOrder.objects.create(**values)
            order = OutsourcingOrder.objects.create(code=code, production_order=production, customer=production.customer,
                material=production.material, product=production.product, due_date=production.due_date,
                steps=[item["process"] for item in operations])
            factories = {}
            operation_rows = []
            for sequence, item in enumerate(operations, 1):
                operation = ProductionOperation.objects.create(production_order=production, sequence=sequence,
                    process=item["process"], requirements=item["requirements"])
                operation_rows.append(operation)
                if item["factory"]:
                    factory = item["factory"]
                    bind_process_factory(order, sequence, factory)
                    factories[sequence] = factory
            ingots = {}
            for material_code, item in materials.items():
                ingots[material_code] = OutsourcingIngot.objects.create(order=order, factory=factories[1], **item)
            captures = []
            seen = {}
            process_records = []
            for operation, item in zip(operation_rows, operations):
                seen[operation.process] = seen.get(operation.process, 0) + 1
                for row in item["records"]:
                    ingot = ingots[row["material_code"]]
                    captures.append(save_record(ingot, operation, factories[operation.sequence], row,
                                                seen[operation.process], blob, provenance, saved))
                    if operation.sequence == ingot.completed_steps + 1:
                        ingot.completed_steps = operation.sequence
                        ingot.factory = factories[operation.sequence]
                    process_records.append({"process": PROCESSES[operation.process], "date": row["date"].isoformat(),
                        "factory": item["factory"], "details": row["note"], "page": row["pages"][0]})
            for ingot in ingots.values():
                ingot.save(update_fields=["completed_steps", "factory"])
            complete_recorded_linear_route(order)
            for capture in captures:
                refresh_record(capture)
            production.quality_file.save(f"{uuid.uuid4().hex}.pdf", ContentFile(blob), save=False)
            saved.append(production.quality_file)
            production.quality_data = {
                "order_code": production.code, "customer": production.customer, "material": production.material,
                "page_count": pages, "process_records": process_records, "quality_results": draft.get("quality_results", []),
                "chemistry": [], "deliveries": [], "sections": [], "extraction": provenance,
                "reviewed_data": draft, "note": "由DeepSeek读取原件，人工核对后录入；缺失的工序重量保留为空，不按成品重量代填。",
            }
            production.save(update_fields=["quality_file", "quality_data"])
            if entry_job:
                PdfImportJob.objects.filter(pk=entry_job.pk).update(
                    state="imported", order=order, detail="已确认录入。", updated_at=timezone.now())
        return order
    except Exception:
        for field in saved:
            field.delete(save=False)
        raise
