"""照片上传及旧版人工报工附件入口。"""
import hashlib
import fitz
from django.core.files.base import ContentFile
from apps.outsourcing.models import OutsourcingCapture
from ..constants import PHOTO_KINDS
from ..demo import demo_photo, demo_values
from ..orders.production import capture_operation
from ..validation import fail, ingot_object


def create_capture(data, files):
    if files.get("photo"):
        return create_watermark_capture(data, files["photo"])
    ingot = ingot_object(data.get("ingot_id"))
    operation = capture_operation(data, ingot)
    if operation and operation.sequence != ingot.completed_steps + 1:
        fail("照片所选工序与当前加工道次不一致。")
    if ingot.completed_steps >= len(ingot.order.steps):
        fail("该钢锭已完成加工，不能继续报工。")
    mode = data.get("mode")
    if mode not in ["demo", "manual"]:
        fail("请选择模拟识别或人工补录。")
    blobs = {}
    extensions = {}
    for kind, label in PHOTO_KINDS.items():
        uploaded = files.get(f"{kind}_photo")
        if not uploaded:
            fail(f"请上传{label}照片。")
        blobs[kind], extensions[kind] = validate_photo(uploaded, label=label)
    fingerprint = hashlib.sha256(b"".join(hashlib.sha256(blobs[kind]).digest() for kind in PHOTO_KINDS)).hexdigest()
    previous = OutsourcingCapture.objects.filter(fingerprint=fingerprint).first()
    if previous:
        if previous.ingot_id != ingot.pk or previous.version != ingot.version or hasattr(previous, "record"):
            fail("这组照片已用于其他报工或进度已变化，请重新拍照。")
        if operation and previous.operation_id not in [None, operation.pk]:
            fail("这组照片已关联其他工序。")
        if operation and not previous.operation_id:
            previous.operation = operation
            previous.save(update_fields=["operation"])
        return previous
    recognized = {}
    if mode == "demo":
        recognized = demo_values(ingot, ingot.completed_steps + 1)
        if any(blobs[kind] != demo_photo(ingot, ingot.completed_steps + 1, kind) for kind in PHOTO_KINDS):
            fail("模拟识别只接受本钢锭当前工序的原始示例照片。真实照片请使用人工补录。")
    capture = OutsourcingCapture(ingot=ingot, operation=operation, version=ingot.version, mode=mode, recognized=recognized, fingerprint=fingerprint)
    saved = []
    try:
        for kind in PHOTO_KINDS:
            field = getattr(capture, f"{kind}_photo")
            field.save(f"{kind}.{extensions[kind]}", ContentFile(blobs[kind]), save=False)
            saved.append(field)
        capture.save()
    except Exception:
        for field in saved:
            field.delete(save=False)
        raise
    return capture


def validate_photo(uploaded, max_side=16000, label=""):
    if uploaded.size > 10 * 1024 * 1024:
        fail(f"{label + '照片' if label else '单张照片'}超过 10MB，请压缩后重试。")
    blob = uploaded.read()
    if blob.startswith(b"\x89PNG\r\n\x1a\n"):
        extension = "png"
    elif blob.startswith(b"\xff\xd8\xff"):
        extension = "jpg"
    elif blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
        extension = "webp"
    else:
        fail("仅支持有效的 PNG、JPG、WebP 图片。")
    try:
        with fitz.open(stream=blob, filetype=extension) as image:
            if len(image) != 1 or max(image[0].rect.width, image[0].rect.height) > 16000:
                fail("图片尺寸过大或格式不受支持。")
            if max(image[0].rect.width, image[0].rect.height) > max_side:
                fail(f"图片边长不能超过{max_side}像素，请压缩后上传。")
    except (RuntimeError, ValueError):
        if label:
            fail(f"{label}照片无法读取。")
        fail("照片无法读取，请重新拍照。")
    return blob, extension


def create_watermark_capture(data, uploaded):
    ingot = ingot_object(data.get("ingot_id"))
    operation = capture_operation(data, ingot)
    mode = data.get("mode")
    if mode not in ["demo", "manual"]:
        fail("请选择模拟识别或人工补录。")
    blob, extension = validate_photo(uploaded)
    fingerprint = hashlib.sha256(b"watermark:" + blob).hexdigest()
    previous = OutsourcingCapture.objects.filter(fingerprint=fingerprint).first()
    if previous:
        if previous.ingot_id != ingot.pk or hasattr(previous, "record"):
            fail("该照片已用于报工或钢锭进度已变化，请核对后重新上传。")
        if operation and previous.operation_id and previous.operation_id != operation.pk:
            fail("该照片已关联其他工序，不能重复用于不同工序。")
        if operation and previous.recognized and previous.recognized.get("sequence") != operation.sequence:
            fail("照片识别的工序道次与所选工序不一致。")
        if operation and not previous.operation_id:
            previous.operation = operation
            previous.save(update_fields=["operation"])
        if previous.version != ingot.version:
            # Delayed photos cannot be retaken. Re-uploading an unused photo explicitly
            # rechecks it against the latest ingot; its original OCR snapshot is retained.
            previous.version = ingot.version
            previous.save(update_fields=["version"])
        return previous
    recognized = {}
    if mode == "demo":
        try:
            sequence = int(data.get("sequence", 0))
        except (ValueError, TypeError):
            fail("模拟工序序号无效。")
        recognized = demo_values(ingot, sequence)
        if operation and operation.sequence != sequence:
            fail("照片识别的工序道次与所选工序不一致。")
        if blob != demo_photo(ingot, sequence, "watermark"):
            fail("模拟识别只接受该钢锭的原始水印示例照片。真实照片请人工核对。")
    capture = OutsourcingCapture(ingot=ingot, operation=operation, version=ingot.version, mode=mode, recognized=recognized, fingerprint=fingerprint)
    try:
        capture.photo.save(f"watermark.{extension}", ContentFile(blob), save=False)
        capture.save()
    except Exception:
        if capture.photo:
            capture.photo.delete(save=False)
        raise
    return capture
