"""Celery entry point for Vercel Queues (Module 7).

On Vercel there is no long-running `celery worker`: the build turns this Celery app into a
private, queue-triggered function (``[[tool.vercel.subscribers]]`` in pyproject.toml), and each
job runs in one invocation. Importing the task modules registers the tasks it can run.
"""

from app.workers.celery_app import celery_app
from app.workers.tasks import fixes, scans, system  # noqa: F401  (registers the tasks)

app = celery_app

__all__ = ["app"]
