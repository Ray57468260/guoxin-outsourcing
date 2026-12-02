"""PDF后台任务生命周期：持久化进度、断点重试与确认。"""
import hashlib
import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.files.base import ContentFile
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from common.deepseek_client import DeepSeekClient, DeepSeekError
from apps.outsourcing.models import PdfImportJob
from . import recognition, persistence
from .schema import SALT
from .validation import read_pdf
from ..validation import fail
from apps.accounts.permissions import role_of
from django.http import Http404


logger = logging.getLogger(__name__)
ACTIVE_STATES = ["queued", "running", "retrying"]
RETENTION = timedelta(hours=24)
STALE_AFTER = timedelta(minutes=15)


def dispatch(job):
    from apps.outsourcing.tasks import recognize_pdf

    try:
        recognize_pdf.apply_async(args=[str(job.pk), str(job.run_id)], retry=False)
    except Exception:
        logger.warning("PDF task dispatch failed: %s", job.pk)
        PdfImportJob.objects.filter(pk=job.pk, run_id=job.run_id, state="queued").update(
            state="failed", detail="后台队列暂不可用，请启动Redis和Celery后点击重试。", updated_at=timezone.now())


def create(upload, owner=None):
    blob, pages = read_pdf(upload)
    job = PdfImportJob(owner=owner, filename=upload.name[:255], file_size=len(blob), page_count=pages,
        sha256=hashlib.sha256(blob).hexdigest(), expires_at=timezone.now() + RETENTION,
        detail="已上传，等待后台识别。")
    job.source_file.save(f"{job.pk}.pdf", ContentFile(blob), save=False)
    try:
        job.save()
    except Exception:
        job.source_file.delete(save=False)
        raise
    transaction.on_commit(lambda: dispatch(job))
    return job


def get_job(pk, user=None):
    job = get_object_or_404(PdfImportJob, pk=pk)
    if user is not None and role_of(user) != "admin" and job.owner_id != user.pk:
        raise Http404("识别任务不存在。")
    now = timezone.now()
    if job.expires_at <= now:
        fail("这次识别已超过24小时，请重新上传文件。")
    if job.state in ACTIVE_STATES and job.updated_at < now - STALE_AFTER:
        PdfImportJob.objects.filter(pk=job.pk, run_id=job.run_id, state=job.state,
            updated_at=job.updated_at).update(state="failed", updated_at=now,
                detail="后台任务长时间未响应，请检查Celery运行状态后重试；已识别页面会保留。")
        job.refresh_from_db()
    return job


def payload(job):
    data = {"id": str(job.pk), "state": job.state, "filename": job.filename,
        "file_size": job.file_size, "page_count": job.page_count,
        "completed_pages": job.completed_pages, "detail": job.detail,
        "expires_at": job.expires_at.isoformat(),
        "source_url": f"/api/outsourcing/pdf-import/jobs/{job.pk}/source/"}
    if job.state == "ready":
        # The server stores the provenance; clients only need the editable draft.
        data["result"] = {key: value for key, value in job.result.items() if key != "token"}
    if job.order_id:
        data["order"] = {"id": str(job.order_id), "code": job.order.code}
    return data


def retry(pk, user=None):
    job = get_job(pk, user=user)
    if job.state != "failed":
        fail("仅失败的识别任务可以重试，请查看当前进度。")
    run_id = uuid.uuid4()
    updated = PdfImportJob.objects.filter(pk=job.pk, state="failed", run_id=job.run_id).update(
        state="queued", run_id=run_id, detail="等待继续识别，已完成页面将复用。", updated_at=timezone.now())
    if not updated:
        fail("任务状态已变化，请刷新后重试。")
    job.refresh_from_db()
    transaction.on_commit(lambda: dispatch(job))
    return job


def update_running(job, **values):
    return PdfImportJob.objects.filter(pk=job.pk, run_id=job.run_id, state="running", expires_at__gt=timezone.now()).update(
        updated_at=timezone.now(), **values)


def run(pk, run_id):
    """只有当前执行代次可写进度，旧worker或重复投递不会覆盖新任务。"""
    now = timezone.now()
    claimed = PdfImportJob.objects.filter(pk=pk, run_id=run_id, state__in=["queued", "retrying"],
        expires_at__gt=now).update(state="running", detail="正在读取原件页面。", updated_at=now)
    if not claimed:
        return
    job = PdfImportJob.objects.get(pk=pk)

    client = DeepSeekClient()
    if not client.config.configured:
        fail("尚未配置DeepSeek，请在凭据配置中填写后重试。")
    if client.config.model == "deepseek-v4-pro":
        fail("PDF识别需要读取扫描页，请选择deepseek-flash后重试。")
    with job.source_file.open("rb") as source:
        blob = source.read()
    if hashlib.sha256(blob).hexdigest() != job.sha256:
        fail("后台保存的原件已变化，请重新上传文件。")
    batch_size = max(1, min(10, int(settings.PDF_IMPORT_BATCH_PAGES)))
    evidence = list(job.evidence)
    for start in range(job.completed_pages + 1, job.page_count + 1, batch_size):
        end = min(start + batch_size - 1, job.page_count)
        if not update_running(job, detail=f"正在识别第{start}–{end}页，共{job.page_count}页。"):
            return
        evidence.extend(recognition.read_page_batch(client, blob, start, end))
        if not update_running(job, evidence=evidence, completed_pages=end):
            return
    if not update_running(job, detail="页面识别完成，正在关联材料、工序和加工履历。"):
        return
    extracted, model = recognition.assemble_draft(client, evidence)
    result = recognition.build_result(extracted, {"sha256": job.sha256, "filename": job.filename,
        "page_count": job.page_count, "model": model, "page_evidence": evidence})
    update_running(job, state="ready", result=result, model=model, detail="识别完成，请核对后录入。")


def record_failure(pk, run_id, error, retrying=False):
    current = PdfImportJob.objects.filter(pk=pk, run_id=run_id, state="running")
    if not current.exists():
        return 0
    if isinstance(error, ValidationError):
        detail = str(error.detail.get("detail", "识别内容无效，请重试。"))
    elif isinstance(error, DeepSeekError):
        detail = str(error)
    else:
        logger.exception("PDF recognition failed: %s", pk)
        detail = "后台识别失败，请重试；已完成页面会保留。"
    if retrying:
        detail += " 将自动重试，已完成页面会保留。"
    return current.update(
        state="retrying" if retrying else "failed", detail=detail[:500], updated_at=timezone.now())


def confirm(pk, draft, user=None):
    job = get_job(pk, user=user)
    if job.order_id:
        return job.order
    if job.state != "ready":
        fail("文件尚未识别完成，请等待后再录入。")
    provenance = signing.loads(job.result["token"], salt=SALT)
    with job.source_file.open("rb") as source:
        return persistence.import_draft(draft, source.read(), provenance, entry_job=job)


def cleanup_expired():
    now = timezone.now()
    # Never delete a file being read by a live worker.
    jobs = PdfImportJob.objects.filter(expires_at__lt=now).exclude(
        state__in=ACTIVE_STATES, updated_at__gt=now - STALE_AFTER)
    count = 0
    for job in jobs.iterator():
        job.source_file.delete(save=False)
        job.delete()
        count += 1
    return count
