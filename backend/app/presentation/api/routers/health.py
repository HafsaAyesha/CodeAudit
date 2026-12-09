from fastapi import APIRouter, Depends

from app.business.services.system import health as health_service
from app.business.transactions import UnitOfWork
from app.presentation.dependencies.database import get_uow

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness probe: the API process is up."""
    return {"status": "ok"}


@router.get("/health/ready")
def ready(uow: UnitOfWork = Depends(get_uow)) -> dict[str, str]:
    """Readiness probe: the API can reach the database."""
    health_service.database_ready(uow)
    return {"status": "ok", "database": "ok"}
