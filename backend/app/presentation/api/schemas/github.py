"""Response bodies for the GitHub tab (MK3.2)."""

from pydantic import BaseModel

from app.business.services.repositories import github_connections
from app.core.config import get_settings
from app.persistence.database.models import GitHubConnection


class ConnectionOut(BaseModel):
    configured: bool
    connected: bool
    status: str | None = None  # CONNECTED | INVALID
    account_login: str | None = None
    account_type: str | None = None
    repository_count: int | None = None
    connected_at: str | None = None
    last_refreshed_at: str | None = None
    manage_url: str | None = None
    permissions: list[dict]

    @classmethod
    def from_connection(cls, conn: GitHubConnection | None) -> "ConnectionOut":
        out = cls(
            configured=get_settings().github_configured,
            connected=False,
            permissions=github_connections.PERMISSIONS,
        )
        if conn is None:
            return out
        return out.model_copy(
            update={
                "connected": True,
                "status": conn.status,
                "account_login": conn.account_login,
                "account_type": conn.account_type,
                "repository_count": conn.repository_count,
                "connected_at": conn.connected_at.isoformat(),
                "last_refreshed_at": conn.last_refreshed_at.isoformat()
                if conn.last_refreshed_at
                else None,
                "manage_url": github_connections.manage_url(conn),
            }
        )


class RepoOut(BaseModel):
    id: int
    full_name: str
    name: str
    private: bool
    default_branch: str
    updated_at: str | None
    project: str | None = None  # MK3.2 "In project": the user's project for this repository


class RepoListOut(BaseModel):
    repositories: list[RepoOut]
    last_refreshed_at: str
