"""Fix generation and fix validation jobs: run the business workflows in the worker."""

import time

from celery.exceptions import SoftTimeLimitExceeded

from app.business.transactions import new_unit_of_work
from app.business.workflows import fix_generation, fix_validation
from app.core.config import get_settings
from app.persistence.redis.jobs import GENERATE_FIXES, VALIDATE_FIXES
from app.workers.celery_app import celery_app


@celery_app.task(name=GENERATE_FIXES)
def generate_fixes_task(jobs: list[list[int]]) -> None:
    with new_unit_of_work() as uow:
        fix_generation.generate(uow, [(int(a), int(b)) for a, b in jobs])


@celery_app.task(name=VALIDATE_FIXES)
def validate_fixes_task(validation_id: int) -> None:
    deadline = time.monotonic() + get_settings().scan_time_limit_seconds
    with new_unit_of_work() as uow:
        try:
            fix_validation.run_validation(uow, validation_id, deadline=deadline)
        except SoftTimeLimitExceeded:
            fix_validation.fail(uow, validation_id, fix_validation.TIMED_OUT)
        except Exception as exc:
            fix_validation.crashed(uow, validation_id, exc)
