"""AI Providers settings (MK3.4, FR3.22 to FR3.26).

HTTP only: the rules are in app.business.services.profile.provider_keys.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.business.services.profile import provider_keys
from app.persistence.database.models import User
from app.persistence.database.session import get_db
from app.presentation.api.schemas.provider_keys import ApiKeyIn, DefaultIn
from app.presentation.dependencies.auth import current_user

router = APIRouter(prefix="/me/llm-providers", tags=["ai providers"])


@router.get("")
def list_providers(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """FR3.22, FR3.26, E3.27."""
    return provider_keys.overview(db, user)


@router.put("/default")
def set_default(body: DefaultIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """FR3.24, E3.31."""
    provider_keys.set_default(db, user, body.provider)
    return provider_keys.overview(db, user)


@router.put("/{provider}")
def save_key(
    provider: str,
    body: ApiKeyIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """FR3.23, E3.28 to E3.30."""
    provider_keys.save_key(db, user, provider, body.api_key)
    return provider_keys.overview(db, user)


@router.delete("/{provider}")
def remove_key(provider: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """FR3.25, E3.32."""
    provider_keys.remove_key(db, user, provider)
    return provider_keys.overview(db, user)
