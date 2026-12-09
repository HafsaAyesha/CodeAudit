"""GitHub connections, local repositories and stored files (SDS 3.5.4 to 3.5.6)."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.persistence.database.models.base import Base


class GitHubConnection(Base):
    __tablename__ = "github_connections"
    __table_args__ = (
        UniqueConstraint("user_id", "installation_id"),
        CheckConstraint("account_type IN ('USER', 'ORGANIZATION')", name="account_type"),
        CheckConstraint("status IN ('CONNECTED', 'INVALID')", name="status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    installation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    account_login: Mapped[str] = mapped_column(String(100), nullable=False)
    account_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    repository_count: Mapped[int | None] = mapped_column(Integer)
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LocalRepository(Base):
    __tablename__ = "local_repositories"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    latest_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    archive_path: Mapped[str | None] = mapped_column(Text)  # storage key of the latest archive
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    versions: Mapped[list["RepositoryVersion"]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="RepositoryVersion.version_number.desc()",
    )


class RepositoryVersion(Base):
    __tablename__ = "repository_versions"
    __table_args__ = (
        UniqueConstraint("local_repository_id", "version_number"),
        CheckConstraint("version_number >= 1", name="version_number"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    local_repository_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("local_repositories.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    archive_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    extracted_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    python_file_count: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    repository: Mapped[LocalRepository] = relationship(back_populates="versions")


class StoredFile(Base):
    """Blob storage in PostgreSQL, used in production so the API and the worker (separate
    Railway services that cannot share a volume) see the same archives."""

    __tablename__ = "stored_files"

    key: Mapped[str] = mapped_column(String(500), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
