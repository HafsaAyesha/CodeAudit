"""AI Providers settings (MK3.4, FR3.22 to FR3.26).

HTTP only: the rules are in app.business.services.profile.provider_keys.
"""

from fastapi import APIRouter, Depends

from app.business.entities import User
from app.business.services.profile import provider_keys
from app.business.transactions import UnitOfWork
from app.presentation.api.schemas.provider_keys import ApiKeyIn, DefaultIn
from app.presentation.dependencies.auth import current_user
from app.presentation.dependencies.database import get_uow

router = APIRouter(prefix="/me/llm-providers", tags=["ai providers"])


@router.get("")
def list_providers(user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)):
    """FR3.22, FR3.26, E3.27."""
    return provider_keys.overview(uow, user)


@router.put("/default")
def set_default(
    body: DefaultIn, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    """FR3.24, E3.31."""
    provider_keys.set_default(uow, user, body.provider)
    return provider_keys.overview(uow, user)


@router.put("/{provider}")
def save_key(
    provider: str,
    body: ApiKeyIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    """FR3.23, E3.28 to E3.30."""
    provider_keys.save_key(uow, user, provider, body.api_key, body.base_url, body.model)
    return provider_keys.overview(uow, user)


@router.delete("/{provider}")
def remove_key(
    provider: str, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    """FR3.25, E3.32."""
    provider_keys.remove_key(uow, user, provider)
    return provider_keys.overview(uow, user)
