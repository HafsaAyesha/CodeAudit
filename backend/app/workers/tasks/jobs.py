"""Background tasks run by the Celery worker."""

import time

from celery.exceptions import SoftTimeLimitExceeded

from app.core.config import get_settings
from app.persistence.database.session import get_sessionmaker
from app.workers.celery_app import celery_app


@celery_app.task(name="codeaudit.ping")
def ping() -> str:
    return "pong"


@celery_app.task(name="codeaudit.run_scan")
def run_scan_task(scan_id: int) -> None:
    from app.business.workflows.scan import _fail, run_scan
    from app.persistence.database.models import Scan

    deadline = time.monotonic() + get_settings().scan_time_limit_seconds
    with get_sessionmaker()() as db:
        try:
            run_scan(db, scan_id, deadline=deadline)
        except SoftTimeLimitExceeded:
            scan = db.get(Scan, scan_id)
            if scan is not None:
                _fail(db, scan, "Exceeded the 30-minute limit.")


@celery_app.task(name="codeaudit.generate_fixes")
def generate_fixes_task(jobs: list[list[int]]) -> None:
    from app.business.workflows.fix_generation import generate

    with get_sessionmaker()() as db:
        generate(db, [(int(a), int(b)) for a, b in jobs])


@celery_app.task(name="codeaudit.validate_fixes")
def validate_fixes_task(validation_id: int) -> None:
    from app.business.workflows.fix_validation import TIMED_OUT, fail, run_validation

    deadline = time.monotonic() + get_settings().scan_time_limit_seconds
    with get_sessionmaker()() as db:
        try:
            run_validation(db, validation_id, deadline=deadline)
        except SoftTimeLimitExceeded:
            fail(db, validation_id, TIMED_OUT)
