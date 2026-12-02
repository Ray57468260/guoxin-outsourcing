from celery import shared_task

from common.deepseek_client import DeepSeekError, DeepSeekAuthenticationError, DeepSeekConfigurationError
from .pdf_import import jobs as pdf_jobs


@shared_task(bind=True, max_retries=2, name="outsourcing.tasks.recognize_pdf", ignore_result=True)
def recognize_pdf(self, job_id, run_id):
    try:
        pdf_jobs.run(job_id, run_id)
    except (DeepSeekAuthenticationError, DeepSeekConfigurationError) as error:
        pdf_jobs.record_failure(job_id, run_id, error)
    except DeepSeekError as error:
        retrying = self.request.retries < self.max_retries
        updated = pdf_jobs.record_failure(job_id, run_id, error, retrying=retrying)
        if retrying and updated:
            raise self.retry(exc=error, countdown=15 * (self.request.retries + 1))
    except Exception as error:
        pdf_jobs.record_failure(job_id, run_id, error)


@shared_task(name="outsourcing.tasks.cleanup_pdf_imports", ignore_result=True)
def cleanup_pdf_imports():
    return pdf_jobs.cleanup_expired()
