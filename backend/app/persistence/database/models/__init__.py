"""ORM models. Import every model module here so Alembic autogenerate can see it."""

from app.persistence.database.models.ai import (
    Delivery,
    FixSuggestion,
    LLMRequest,
    ProviderKey,
    Validation,
    ValidationFix,
)
from app.persistence.database.models.base import Base
from app.persistence.database.models.project import (
    ArchitectureLayer,
    LayerDependency,
    Project,
    ProjectConfiguration,
)
from app.persistence.database.models.repository import (
    GitHubConnection,
    LocalRepository,
    RepositoryVersion,
    StoredFile,
)
from app.persistence.database.models.scan import (
    AnalyserRun,
    Finding,
    PrComment,
    Scan,
    ScanAnalyserCoverage,
    ScanFinding,
)
from app.persistence.database.models.user import PasswordResetToken, User, UserSession

__all__ = [
    "Delivery",
    "Validation",
    "ValidationFix",
    "FixSuggestion",
    "LLMRequest",
    "ProviderKey",
    "AnalyserRun",
    "Finding",
    "Scan",
    "ScanAnalyserCoverage",
    "ScanFinding",
    "PrComment",
    "ArchitectureLayer",
    "Base",
    "LayerDependency",
    "Project",
    "ProjectConfiguration",
    "GitHubConnection",
    "LocalRepository",
    "PasswordResetToken",
    "RepositoryVersion",
    "StoredFile",
    "User",
    "UserSession",
]
