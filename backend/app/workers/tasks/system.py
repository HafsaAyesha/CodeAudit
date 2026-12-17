"""Worker liveness task, and the start-up sweep of stale workspaces."""

from celery.signals import worker_ready

from app.business.workflows import maintenance
from app.workers.celery_app import celery_app


@celery_app.task(name="codeaudit.ping")
def ping() -> str:
    return "pong"


@worker_ready.connect
def sweep_workspaces_on_start(**_kwargs) -> None:
    """Runs once in the main worker process, before it takes any task (Table 2.20)."""
    maintenance.sweep_stale_workspaces()
