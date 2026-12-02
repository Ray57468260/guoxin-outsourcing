import apps.outsourcing.models
import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ProductionOrder",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("code", models.CharField(max_length=60, unique=True, verbose_name="生产订单号")),
                ("customer", models.CharField(blank=True, max_length=120)),
                ("product", models.CharField(max_length=120)),
                ("material", models.CharField(max_length=60)),
                ("batch", models.CharField(max_length=80, verbose_name="生产批次")),
                ("quantity", models.DecimalField(decimal_places=3, max_digits=12, verbose_name="计划重量（kg）")),
                ("due_date", models.DateField()),
                ("is_demo", models.BooleanField(default=False)),
                ("quality_file", models.FileField(blank=True, upload_to="quality_documents/")),
                ("quality_data", models.JSONField(blank=True, default=dict)),
            ],
            options={
                "db_table": "outsourcing_productionorder",
                "ordering": ["code"],
            },
        ),
        migrations.CreateModel(
            name="ProductionOperation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("sequence", models.PositiveIntegerField()),
                ("process", models.CharField(max_length=30)),
                ("requirements", models.JSONField(default=dict)),
                ("production_order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="operations", to="outsourcing.productionorder")),
            ],
            options={
                "db_table": "outsourcing_productionoperation",
                "ordering": ["sequence"],
                "constraints": [models.UniqueConstraint(fields=("production_order", "sequence"), name="production_order_operation_sequence")],
            },
        ),
        migrations.CreateModel(
            name="OutsourcingOrder",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("code", models.CharField(max_length=60, unique=True)),
                ("customer", models.CharField(max_length=120)),
                ("product", models.CharField(max_length=120)),
                ("material", models.CharField(max_length=60)),
                ("steps", models.JSONField(default=list)),
                ("due_date", models.DateField(blank=True, null=True)),
                ("is_demo", models.BooleanField(default=False)),
                ("production_order", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="outsourcing_orders", to="outsourcing.productionorder")),
            ],
            options={
                "db_table": "outsourcing_outsourcingorder",
                "ordering": ["code"],
            },
        ),
        migrations.CreateModel(
            name="PdfImportJob",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("source_file", models.FileField(upload_to="pdf_import_jobs/")),
                ("filename", models.CharField(max_length=255)),
                ("file_size", models.PositiveIntegerField()),
                ("page_count", models.PositiveIntegerField()),
                ("sha256", models.CharField(max_length=64)),
                ("state", models.CharField(db_index=True, default="queued", max_length=20)),
                ("run_id", models.UUIDField(default=uuid.uuid4)),
                ("completed_pages", models.PositiveIntegerField(default=0)),
                ("evidence", models.JSONField(default=list)),
                ("result", models.JSONField(default=dict)),
                ("model", models.CharField(blank=True, max_length=100)),
                ("detail", models.CharField(blank=True, max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("order", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to="outsourcing.outsourcingorder")),
                ("owner", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name="OutsourcingProcessFactory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("sequence", models.PositiveIntegerField()),
                ("factory", models.CharField(blank=True, max_length=120)),
                ("order", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="process_factories", to="outsourcing.outsourcingorder")),
            ],
            options={
                "db_table": "outsourcing_outsourcingprocessfactory",
                "constraints": [models.UniqueConstraint(fields=("order", "sequence"), name="outsourcing_order_process_factory")],
            },
        ),
        migrations.CreateModel(
            name="OutsourcingIngot",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("code", models.CharField(max_length=80, unique=True)),
                ("furnace", models.CharField(max_length=40)),
                ("produced_date", models.DateField(blank=True, null=True)),
                ("factory", models.CharField(blank=True, max_length=120)),
                ("initial_weight", models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ("current_weight", models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ("completed_steps", models.PositiveIntegerField(default=0)),
                ("version", models.PositiveIntegerField(default=1)),
                ("assignments", models.JSONField(default=list)),
                ("photo_code", models.CharField(default=apps.outsourcing.models.material_photo_code, editable=False, max_length=43, unique=True)),
                ("photo_upload_enabled", models.BooleanField(default=True)),
                ("photo_upload_day", models.DateField(blank=True, editable=False, null=True)),
                ("photo_upload_count", models.PositiveIntegerField(default=0, editable=False)),
                ("order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ingots", to="outsourcing.outsourcingorder")),
            ],
            options={
                "db_table": "outsourcing_outsourcingingot",
                "ordering": ["code"],
            },
        ),
        migrations.CreateModel(
            name="MaterialPiece",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.PositiveIntegerField()),
                ("photo_code", models.CharField(default=apps.outsourcing.models.material_photo_code, editable=False, max_length=43, unique=True)),
                ("ingot", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="pieces", to="outsourcing.outsourcingingot")),
            ],
            options={
                "ordering": ["number"],
                "constraints": [models.UniqueConstraint(fields=("ingot", "number"), name="material_piece_number")],
            },
        ),
        migrations.CreateModel(
            name="OutsourcingCapture",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField()),
                ("mode", models.CharField(max_length=20)),
                ("process", models.CharField(blank=True, max_length=30)),
                ("process_pass", models.PositiveIntegerField(default=0)),
                ("session_id", models.UUIDField(blank=True, null=True, unique=True)),
                ("recognition_status", models.CharField(default="pending", max_length=20)),
                ("recognized", models.JSONField(default=dict)),
                ("context", models.JSONField(default=dict)),
                ("archived_data", models.JSONField(default=dict)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archived_by", models.CharField(blank=True, max_length=80)),
                ("fingerprint", models.CharField(max_length=64, unique=True)),
                ("plate_photo", models.FileField(blank=True, upload_to=apps.outsourcing.models.outsourcing_photo_path)),
                ("process_photo", models.FileField(blank=True, upload_to=apps.outsourcing.models.outsourcing_photo_path)),
                ("weight_photo", models.FileField(blank=True, upload_to=apps.outsourcing.models.outsourcing_photo_path)),
                ("photo", models.FileField(blank=True, upload_to=apps.outsourcing.models.outsourcing_photo_path)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("ingot", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="captures", to="outsourcing.outsourcingingot")),
                ("operation", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="captures", to="outsourcing.productionoperation")),
            ],
            options={
                "db_table": "outsourcing_outsourcingcapture",
            },
        ),
        migrations.CreateModel(
            name="OutsourcingCaptureImage",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("position", models.PositiveIntegerField()),
                ("file", models.FileField(upload_to=apps.outsourcing.models.processing_image_path)),
                ("capture", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="extra_images", to="outsourcing.outsourcingcapture")),
            ],
            options={
                "db_table": "outsourcing_outsourcingcaptureimage",
                "ordering": ["position"],
            },
        ),
        migrations.CreateModel(
            name="ProcessTrackingRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("process", models.CharField(max_length=30)),
                ("process_pass", models.PositiveIntegerField()),
                ("data", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("ingot", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="process_reports", to="outsourcing.outsourcingingot")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("ingot", "process", "process_pass"), name="process_report_ingot_process_pass")],
            },
        ),
        migrations.CreateModel(
            name="OutsourcingRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("request_id", models.UUIDField(unique=True)),
                ("batch_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("sequence", models.PositiveIntegerField()),
                ("process", models.CharField(max_length=30)),
                ("factory", models.CharField(blank=True, max_length=120)),
                ("input_weight", models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ("output_weight", models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ("operator", models.CharField(max_length=80)),
                ("note", models.CharField(blank=True, max_length=500)),
                ("performed_at", models.DateTimeField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("capture", models.OneToOneField(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="record", to="outsourcing.outsourcingcapture")),
                ("ingot", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="records", to="outsourcing.outsourcingingot")),
                ("operation", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="records", to="outsourcing.productionoperation")),
            ],
            options={
                "db_table": "outsourcing_outsourcingrecord",
                "ordering": ["sequence"],
                "constraints": [models.UniqueConstraint(fields=("ingot", "sequence"), name="outsourcing_ingot_sequence")],
            },
        ),
        migrations.CreateModel(
            name="OutsourcingProgressAdjustment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("request_id", models.UUIDField(unique=True)),
                ("reason", models.CharField(max_length=500)),
                ("before_steps", models.PositiveIntegerField()),
                ("after_steps", models.PositiveIntegerField()),
                ("before", models.JSONField(default=dict)),
                ("request_data", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                ("ingot", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="progress_adjustments", to="outsourcing.outsourcingingot")),
            ],
            options={
                "ordering": ["-created_at", "-pk"],
            },
        ),
        migrations.CreateModel(
            name="MaterialPhotoSubmission",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("submission_id", models.UUIDField()),
                ("upload_group", models.UUIDField(blank=True, db_index=True, null=True)),
                ("photo_index", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("photo_count", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("sha256", models.CharField(max_length=64)),
                ("process", models.CharField(max_length=30)),
                ("process_pass", models.PositiveIntegerField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("capture", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, to="outsourcing.outsourcingcapture")),
                ("ingot", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="public_photo_submissions", to="outsourcing.outsourcingingot")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("ingot", "submission_id"), name="material_photo_submission_unique"),
                    models.UniqueConstraint(fields=("ingot", "upload_group", "photo_index"), name="material_upload_group_index_unique"),
                ],
            },
        ),
        migrations.CreateModel(
            name="ProcessingLot",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("upload_group", models.UUIDField(unique=True)),
                ("sequence", models.PositiveIntegerField()),
                ("process", models.CharField(max_length=30)),
                ("factory", models.CharField(blank=True, max_length=120)),
                ("quantity", models.PositiveIntegerField()),
                ("target_quantity", models.PositiveIntegerField()),
                ("input_weight", models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ("output_weight", models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
                ("values", models.JSONField(default=dict)),
                ("performed_at", models.DateTimeField()),
                ("confirmed_at", models.DateTimeField(auto_now_add=True)),
                ("revision", models.CharField(max_length=64)),
                ("confirmed_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                ("ingot", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="processing_lots", to="outsourcing.outsourcingingot")),
            ],
            options={
                "ordering": ["sequence", "performed_at", "confirmed_at"],
            },
        ),
    ]
