"""Data mapping between ORM rows and business entities.

Every entity field has a column of the same name, so one generic mapper covers all tables:
``to_entity`` copies a row into a new entity, ``to_row`` builds a new row from an entity and
``copy_to_row`` writes an entity's fields back onto the row it came from."""

from dataclasses import fields
from typing import TypeVar

from sqlalchemy import inspect

from app.business import entities as E
from app.persistence.database import models as M

ROW_FOR: dict[type, type] = {
    E.User: M.User,
    E.UserSession: M.UserSession,
    E.PasswordResetToken: M.PasswordResetToken,
    E.GitHubConnection: M.GitHubConnection,
    E.LocalRepository: M.LocalRepository,
    E.RepositoryVersion: M.RepositoryVersion,
    E.Project: M.Project,
    E.ProjectConfiguration: M.ProjectConfiguration,
    E.ArchitectureLayer: M.ArchitectureLayer,
    E.LayerDependency: M.LayerDependency,
    E.Scan: M.Scan,
    E.AnalyserRun: M.AnalyserRun,
    E.ScanAnalyserCoverage: M.ScanAnalyserCoverage,
    E.Finding: M.Finding,
    E.ScanFinding: M.ScanFinding,
    E.PrComment: M.PrComment,
    E.ProviderKey: M.ProviderKey,
    E.FixSuggestion: M.FixSuggestion,
    E.LLMRequest: M.LLMRequest,
    E.Validation: M.Validation,
    E.ValidationFix: M.ValidationFix,
    E.Delivery: M.Delivery,
}
ENTITY_FOR: dict[type, type] = {row: entity for entity, row in ROW_FOR.items()}

T = TypeVar("T")


def to_entity(row: object) -> object:
    cls = ENTITY_FOR[type(row)]
    return cls(**{f.name: getattr(row, f.name) for f in fields(cls)})


def to_entities(rows) -> list:
    return [to_entity(r) for r in rows]


def maybe(row: object | None):
    return None if row is None else to_entity(row)


def to_row(entity: object) -> object:
    """A new row from an entity; ``None`` fields are left to column defaults."""
    values = {f.name: getattr(entity, f.name) for f in fields(entity)}
    return ROW_FOR[type(entity)](**{k: v for k, v in values.items() if v is not None})


def copy_to_row(entity: object, row: object) -> None:
    for f in fields(entity):
        value = getattr(entity, f.name)
        if getattr(row, f.name) != value:
            setattr(row, f.name, value)


def refresh_entity(entity: object, row: object) -> None:
    """Copy generated values (ids, defaults, timestamps) back after a flush."""
    for f in fields(entity):
        setattr(entity, f.name, getattr(row, f.name))


def primary_key(entity: object) -> tuple:
    row_cls = ROW_FOR[type(entity)]
    return tuple(getattr(entity, c.key) for c in inspect(row_cls).primary_key)
