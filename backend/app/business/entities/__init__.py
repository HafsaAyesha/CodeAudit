"""Business entities: plain dataclasses for every stored record.

The persistence layer maps database rows to these classes, so business code never handles
ORM objects or sessions."""

from app.business.entities.ai import (
    Delivery,
    FixSuggestion,
    LLMRequest,
    ProviderKey,
    Validation,
    ValidationFix,
)
from app.business.entities.project import (
    ArchitectureLayer,
    LayerDependency,
    Project,
    ProjectConfiguration,
)
from app.business.entities.repository import GitHubConnection, LocalRepository, RepositoryVersion
from app.business.entities.scan import (
    AnalyserRun,
    Finding,
    PrComment,
    Scan,
    ScanAnalyserCoverage,
    ScanFinding,
)
from app.business.entities.user import PasswordResetToken, User, UserSession

__all__ = [
    "AnalyserRun",
    "ArchitectureLayer",
    "Delivery",
    "Finding",
    "FixSuggestion",
    "GitHubConnection",
    "LLMRequest",
    "LayerDependency",
    "LocalRepository",
    "PasswordResetToken",
    "PrComment",
    "Project",
    "ProjectConfiguration",
    "ProviderKey",
    "RepositoryVersion",
    "Scan",
    "ScanAnalyserCoverage",
    "ScanFinding",
    "User",
    "UserSession",
    "Validation",
    "ValidationFix",
]
