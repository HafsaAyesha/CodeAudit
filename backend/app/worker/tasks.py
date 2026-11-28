"""Background tasks. Scan and validation tasks are added in later milestones."""

from app.worker.celery_app import celery_app


@celery_app.task(name="codeaudit.ping")
def ping() -> str:
    return "pong"
