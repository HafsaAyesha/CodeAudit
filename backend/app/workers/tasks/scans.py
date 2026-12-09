"""Scan job (Module 7): runs the business scan workflow in the worker."""

import time

from celery.exceptions import SoftTimeLimitExceeded

from app.business.transactions import new_unit_of_work
from app.business.workflows import scan as scan_workflow
from app.core.config import get_settings
from app.persistence.redis.jobs import RUN_SCAN
from app.workers.celery_app import celery_app


@celery_app.task(name=RUN_SCAN)
def run_scan_task(scan_id: int) -> None:
    deadline = time.monotonic() + get_settings().scan_time_limit_seconds
    with new_unit_of_work() as uow:
        try:
            scan_workflow.run_scan(uow, scan_id, deadline=deadline)
        except SoftTimeLimitExceeded:
            scan_workflow.fail(uow, scan_id, scan_workflow.TIMED_OUT)
