import uuid
import secrets
from pathlib import Path

from django.db import models
from django.conf import settings


class ProductionOrder(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField("生产订单号", max_length=60, unique=True)
    customer = models.CharField(max_length=120, blank=True)
    product = models.CharField(max_length=120)
    material = models.CharField(max_length=60)
    batch = models.CharField("生产批次", max_length=80)
    quantity = models.DecimalField("计划重量（kg）", max_digits=12, decimal_places=3)
    due_date = models.DateField()
    is_demo = models.BooleanField(default=False)
    quality_file = models.FileField(upload_to="quality_documents/", blank=True)
    quality_data = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "outsourcing_productionorder"
        ordering = ["code"]


class ProductionOperation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    production_order = models.ForeignKey(ProductionOrder, on_delete=models.PROTECT, related_name="operations")
    sequence = models.PositiveIntegerField()
    process = models.CharField(max_length=30)
    requirements = models.JSONField(default=dict)

    class Meta:
        db_table = "outsourcing_productionoperation"
        ordering = ["sequence"]
        constraints = [models.UniqueConstraint(fields=["production_order", "sequence"], name="production_order_operation_sequence")]


class PdfImportJob(models.Model):
    """PDF识别的持久化进度；只有人工确认后才创建业务订单。"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    source_file = models.FileField(upload_to="pdf_import_jobs/")
    filename = models.CharField(max_length=255)
    file_size = models.PositiveIntegerField()
    page_count = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    state = models.CharField(max_length=20, default="queued", db_index=True)
    run_id = models.UUIDField(default=uuid.uuid4)
    completed_pages = models.PositiveIntegerField(default=0)
    evidence = models.JSONField(default=list)
    result = models.JSONField(default=dict)
    model = models.CharField(max_length=100, blank=True)
    detail = models.CharField(max_length=500, blank=True)
    order = models.ForeignKey("OutsourcingOrder", null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField(db_index=True)


class OutsourcingOrder(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=60, unique=True)
    customer = models.CharField(max_length=120)
    product = models.CharField(max_length=120)
    material = models.CharField(max_length=60)
    steps = models.JSONField(default=list)
    due_date = models.DateField(null=True, blank=True)
    is_demo = models.BooleanField(default=False)
    production_order = models.ForeignKey(ProductionOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="outsourcing_orders")

    class Meta:
        db_table = "outsourcing_outsourcingorder"
        ordering = ["code"]


class OutsourcingProcessFactory(models.Model):
    order = models.ForeignKey(OutsourcingOrder, on_delete=models.CASCADE, related_name="process_factories")
    sequence = models.PositiveIntegerField()
    factory = models.CharField(max_length=120, blank=True)

    class Meta:
        db_table = "outsourcing_outsourcingprocessfactory"
        constraints = [models.UniqueConstraint(fields=["order", "sequence"], name="outsourcing_order_process_factory")]


def material_photo_code():
    return secrets.token_urlsafe(32)


class OutsourcingIngot(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=80, unique=True)
    order = models.ForeignKey(OutsourcingOrder, on_delete=models.PROTECT, related_name="ingots")
    furnace = models.CharField(max_length=40)
    produced_date = models.DateField(null=True, blank=True)
    factory = models.CharField(max_length=120, blank=True)
    initial_weight = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    current_weight = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    completed_steps = models.PositiveIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    assignments = models.JSONField(default=list)
    photo_code = models.CharField(max_length=43, unique=True, default=material_photo_code, editable=False)
    photo_upload_enabled = models.BooleanField(default=True)
    photo_upload_day = models.DateField(null=True, blank=True, editable=False)
    photo_upload_count = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        db_table = "outsourcing_outsourcingingot"
        ordering = ["code"]


class MaterialPiece(models.Model):
    ingot = models.ForeignKey(OutsourcingIngot, on_delete=models.PROTECT, related_name="pieces")
    number = models.PositiveIntegerField()
    photo_code = models.CharField(max_length=43, unique=True, default=material_photo_code, editable=False)

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["ingot", "number"], name="material_piece_number")]

    @property
    def code(self):
        return f"{self.ingot.code}-{self.number:03d}"


def outsourcing_photo_path(instance, filename):
    return f"outsourcing/{instance.ingot_id}/{instance.pk}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


class OutsourcingCapture(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ingot = models.ForeignKey(OutsourcingIngot, on_delete=models.PROTECT, related_name="captures")
    operation = models.ForeignKey(ProductionOperation, null=True, blank=True, on_delete=models.PROTECT, related_name="captures")
    version = models.PositiveIntegerField()
    mode = models.CharField(max_length=20)
    process = models.CharField(max_length=30, blank=True)
    process_pass = models.PositiveIntegerField(default=0)
    session_id = models.UUIDField(null=True, blank=True, unique=True)
    recognition_status = models.CharField(max_length=20, default="pending")
    recognized = models.JSONField(default=dict)
    context = models.JSONField(default=dict)
    archived_data = models.JSONField(default=dict)
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.CharField(max_length=80, blank=True)
    fingerprint = models.CharField(max_length=64, unique=True)
    plate_photo = models.FileField(upload_to=outsourcing_photo_path, blank=True)
    process_photo = models.FileField(upload_to=outsourcing_photo_path, blank=True)
    weight_photo = models.FileField(upload_to=outsourcing_photo_path, blank=True)
    photo = models.FileField(upload_to=outsourcing_photo_path, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "outsourcing_outsourcingcapture"


def processing_image_path(instance, filename):
    return f"outsourcing/{instance.capture.ingot_id}/{instance.capture_id}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


class OutsourcingCaptureImage(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    capture = models.ForeignKey(OutsourcingCapture, on_delete=models.CASCADE, related_name="extra_images")
    position = models.PositiveIntegerField()
    file = models.FileField(upload_to=processing_image_path)

    class Meta:
        db_table = "outsourcing_outsourcingcaptureimage"
        ordering = ["position"]


class ProcessTrackingRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ingot = models.ForeignKey(OutsourcingIngot, on_delete=models.PROTECT, related_name="process_reports")
    process = models.CharField(max_length=30)
    process_pass = models.PositiveIntegerField()
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ingot", "process", "process_pass"], name="process_report_ingot_process_pass")]


class OutsourcingRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_id = models.UUIDField(unique=True)
    batch_id = models.UUIDField(null=True, blank=True, db_index=True)
    ingot = models.ForeignKey(OutsourcingIngot, on_delete=models.PROTECT, related_name="records")
    capture = models.OneToOneField(OutsourcingCapture, on_delete=models.PROTECT, null=True, related_name="record")
    operation = models.ForeignKey(ProductionOperation, null=True, blank=True, on_delete=models.PROTECT, related_name="records")
    sequence = models.PositiveIntegerField()
    process = models.CharField(max_length=30)
    factory = models.CharField(max_length=120, blank=True)
    input_weight = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    output_weight = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    operator = models.CharField(max_length=80)
    note = models.CharField(max_length=500, blank=True)
    performed_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "outsourcing_outsourcingrecord"
        ordering = ["sequence"]
        constraints = [models.UniqueConstraint(fields=["ingot", "sequence"], name="outsourcing_ingot_sequence")]


class OutsourcingProgressAdjustment(models.Model):
    """管理员调试进度的审计记录；现行进度仍只使用材料和实际加工流水。"""
    request_id = models.UUIDField(unique=True)
    ingot = models.ForeignKey(OutsourcingIngot, on_delete=models.PROTECT, related_name="progress_adjustments")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    reason = models.CharField(max_length=500)
    before_steps = models.PositiveIntegerField()
    after_steps = models.PositiveIntegerField()
    before = models.JSONField(default=dict)
    request_data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class MaterialPhotoSubmission(models.Model):
    ingot = models.ForeignKey(OutsourcingIngot, on_delete=models.PROTECT, related_name="public_photo_submissions")
    submission_id = models.UUIDField()
    upload_group = models.UUIDField(null=True, blank=True, db_index=True)
    photo_index = models.PositiveSmallIntegerField(null=True, blank=True)
    photo_count = models.PositiveSmallIntegerField(null=True, blank=True)
    sha256 = models.CharField(max_length=64)
    process = models.CharField(max_length=30)
    process_pass = models.PositiveIntegerField()
    capture = models.OneToOneField(OutsourcingCapture, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ingot", "submission_id"], name="material_photo_submission_unique"),
                       models.UniqueConstraint(fields=["ingot", "upload_group", "photo_index"], name="material_upload_group_index_unique")]


class ProcessingLot(models.Model):
    """一次上报经审核形成的一次实际批量加工；未知单根身份不虚构成员。"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ingot = models.ForeignKey(OutsourcingIngot, on_delete=models.PROTECT, related_name="processing_lots")
    upload_group = models.UUIDField(unique=True)
    sequence = models.PositiveIntegerField()
    process = models.CharField(max_length=30)
    factory = models.CharField(max_length=120, blank=True)
    quantity = models.PositiveIntegerField()
    target_quantity = models.PositiveIntegerField()
    input_weight = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    output_weight = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    values = models.JSONField(default=dict)
    performed_at = models.DateTimeField()
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    confirmed_at = models.DateTimeField(auto_now_add=True)
    revision = models.CharField(max_length=64)

    class Meta:
        ordering = ["sequence", "performed_at", "confirmed_at"]
