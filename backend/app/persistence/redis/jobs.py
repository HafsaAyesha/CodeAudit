"""Job dispatch over Celery and Redis (Module 7).

The Celery application is configured here; the worker (``app.workers``) registers its tasks on
it. The API side only sends tasks by name, so business services never import worker code."""

from celery import Celery

from app.core.config import get_settings

RUN_SCAN = "codeaudit.run_scan"
GENERATE_FIXES = "codeaudit.generate_fixes"
VALIDATE_FIXES = "codeaudit.validate_fixes"

settings = get_settings()

celery_app = Celery("codeaudit", broker=settings.redis_url)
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


def dispatch(task_name: str, *args: object) -> None:
    celery_app.send_task(task_name, args=list(args))
