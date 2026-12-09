"""Celery worker entry point (Module 7).

The API process only enqueues jobs; scans and fix validations run in a separate worker
process started with: celery -A app.workers.celery_app worker
"""

from app.persistence.redis.jobs import celery_app

celery_app.conf.update(
    include=["app.workers.tasks.system", "app.workers.tasks.scans", "app.workers.tasks.fixes"]
)

__all__ = ["celery_app"]
