"""Projects, their configuration and architecture (SDS 3.5.8 to 3.5.11)."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.persistence.database.models.base import Base, TimestampMixin


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("user_id", "name"),
        CheckConstraint("source_type IN ('GITHUB', 'LOCAL')", name="source_type"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    source_type: Mapped[str] = mapped_column(String(10), nullable=False)
    github_repo_id: Mapped[int | None] = mapped_column(BigInteger)
    github_repo_full_name: Mapped[str | None] = mapped_column(String(200))
    branch: Mapped[str | None] = mapped_column(String(255))
    local_repository_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("local_repositories.id"), unique=True
    )
    index_path: Mapped[str | None] = mapped_column(Text)
    index_revision: Mapped[str | None] = mapped_column(String(255))
    index_exclusions_hash: Mapped[str | None] = mapped_column(Text)

    configuration: Mapped["ProjectConfiguration"] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    layers: Mapped[list["ArchitectureLayer"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ArchitectureLayer.id",
    )


class ProjectConfiguration(Base):
    __tablename__ = "project_configurations"

    project_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    enabled_analysers: Mapped[list[str]] = mapped_column(ARRAY(String(20)), nullable=False)
    rule_settings: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    thresholds: Mapped[dict] = mapped_column(JSONB, nullable=False)
    exclusions: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    pr_comments_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    project: Mapped[Project] = relationship(back_populates="configuration")


class ArchitectureLayer(Base):
    __tablename__ = "architecture_layers"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    paths: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)

    project: Mapped[Project] = relationship(back_populates="layers")


class LayerDependency(Base):
    """An allowed import direction: modules in from_layer may import from to_layer."""

    __tablename__ = "layer_dependencies"
    __table_args__ = (CheckConstraint("from_layer_id <> to_layer_id", name="not_self"),)

    from_layer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("architecture_layers.id", ondelete="CASCADE"), primary_key=True
    )
    to_layer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("architecture_layers.id", ondelete="CASCADE"), primary_key=True
    )
