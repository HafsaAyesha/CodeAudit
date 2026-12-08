"""Celery application for the analysis worker (Module 7).

The API process only enqueues jobs; scans and fix validations run in a separate worker
process started with: celery -A app.workers.celery_app worker
"""

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery("codeaudit", broker=settings.redis_url, include=["app.workers.tasks.jobs"])
celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    # Hard limit slightly above the 30-minute scan limit so the soft limit can fail the
    # scan cleanly first (CON-2, FR10.x).
    task_soft_time_limit=settings.scan_time_limit_seconds,
    task_time_limit=settings.scan_time_limit_seconds + 60,
    broker_connection_retry_on_startup=True,
)
