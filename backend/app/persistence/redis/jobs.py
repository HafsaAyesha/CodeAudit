"""Job dispatch over Celery and Redis (Module 7).

The Celery application is configured here; the worker (``app.workers``) registers its tasks on
it. The API side only sends tasks by name, so business services never import worker code."""

from celery import Celery

from app.core.config import get_settings

RUN_SCAN = "codeaudit.run_scan"
GENERATE_FIXES = "codeaudit.generate_fixes"
VALIDATE_FIXES = "codeaudit.validate_fixes"

settings = get_settings()

# REDIS_URL with a `celery worker` process, or Vercel Queues ("vercel://") on Vercel, where
# each job runs in a queue-triggered function (app/workers/vercel.py, docs/deployment/vercel.md).
celery_app = Celery("codeaudit", broker=settings.celery_broker_url)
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
if settings.jobs_on_vercel_queues:
    # A delivery stays leased while its function runs (at most 300 seconds), so it is not
    # handed out a second time mid-run. With acks_late, a function that times out leaves the
    # message to be redelivered; the workflows ignore a job that is no longer QUEUED.
    celery_app.conf.broker_transport_options = {"lease_duration": 330}


def dispatch(task_name: str, *args: object) -> None:
    celery_app.send_task(task_name, args=list(args))
