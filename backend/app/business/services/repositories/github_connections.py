"""GitHub App connection rules (FR3.7 to FR3.15, E3.11 to E3.16; MK3.2).

The GitHub REST calls live in app.persistence.github.client; the connection row in
app.persistence.repositories.github_connections. This service joins them under Module 1's rules.
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.business.exceptions import BusinessError, ErrorKind
from app.persistence.database.models import GitHubConnection, User
from app.persistence.github import client as github
from app.persistence.github.client import GitHubError
from app.persistence.repositories import github_connections
from app.persistence.repositories.projects import github_projects_by_repo

PERMISSIONS = github.PERMISSIONS  # FR3.7: what the App asks for, shown on MK3.2
install_url = github.install_url  # FR3.1: start the App install with a CSRF state
authorize_url = github.authorize_url  # FR3.2: user authorization when no installation came back


def manage_url(conn: GitHubConnection) -> str:
    """FR3.10: the installation settings page on GitHub."""
    installation = github.Installation(conn.installation_id, conn.account_login, conn.account_type)
    return github.installation_settings_url(installation, conn.installation_id)


def connection(db: Session, user: User) -> GitHubConnection | None:
    return github_connections.for_user(db, user.id)


def require_connection(db: Session, user: User) -> GitHubConnection:
    conn = connection(db, user)
    if conn is None:
        raise BusinessError(ErrorKind.CONFLICT, "github_not_connected", "Connect GitHub first.")
    if conn.status == "INVALID":
        raise BusinessError(ErrorKind.CONFLICT, "github_invalid", "GitHub authorization required.")
    return conn


def mark_invalid_on_auth_failure(db: Session, conn: GitHubConnection, exc: GitHubError) -> None:
    """E3.16: an auth failure means the App was uninstalled or access was revoked."""
    if exc.auth_failed:
        conn.status = "INVALID"
        db.commit()


def failure(db: Session, conn: GitHubConnection, exc: GitHubError) -> BusinessError:
    """The API error for a failed GitHub call, after recording an auth failure."""
    mark_invalid_on_auth_failure(db, conn, exc)
    return github.api_error(exc)


@dataclass
class LinkResult:
    """Outcome of the callback's GitHub check; exactly one field is set."""

    linked: bool = False
    install_needed: bool = False  # the user has no installation yet: send them to install
    error: str | None = None


def link_installation(
    db: Session, user: User, code: str, installation_id: int | None
) -> LinkResult:
    """E3.12: link the installation only if GitHub confirms, with the user's own OAuth token,
    that this GitHub user can access it. The id from the URL is never trusted on its own."""
    try:
        user_token = github.exchange_user_code(code)
        available = github.user_installation_ids(user_token)
        if installation_id is None:
            if not available:
                return LinkResult(install_needed=True)
            installation_id = min(available)
        elif installation_id not in available:
            return LinkResult(error="That GitHub installation is not available to you.")
        installation = github.get_installation(installation_id)
        repos = github.list_repositories(installation_id)
    except github.GitHubNotConfigured:
        return LinkResult(error="GitHub integration is not configured.")
    except GitHubError as exc:
        return LinkResult(error=str(exc))

    conn = connection(db, user) or GitHubConnection(user_id=user.id)
    conn.installation_id = installation.id
    conn.account_login = installation.account_login
    conn.account_type = installation.account_type
    conn.status = "CONNECTED"
    conn.repository_count = len(repos)
    conn.connected_at = github.utcnow()
    conn.last_refreshed_at = github.utcnow()
    github_connections.save(db, conn)
    db.commit()
    return LinkResult(linked=True)


def refresh_repositories(
    db: Session, user: User
) -> tuple[list[github.Repo], dict[int, str], GitHubConnection]:
    """FR3.12, FR3.14: always reloaded from GitHub (no webhooks). Returns the repositories,
    the user's project name per repository id ("In project") and the updated connection."""
    conn = require_connection(db, user)
    try:
        repos = github.list_repositories(conn.installation_id)
    except GitHubError as exc:
        raise failure(db, conn, exc) from exc
    conn.repository_count = len(repos)
    conn.last_refreshed_at = github.utcnow()
    db.commit()
    return repos, github_projects_by_repo(db, user.id), conn


def branches(db: Session, user: User, full_name: str) -> list[str]:
    conn = require_connection(db, user)
    try:
        found = github.ensure_repository(conn.installation_id, full_name)
        return github.list_branches(conn.installation_id, found.full_name)
    except GitHubError as exc:
        raise failure(db, conn, exc) from exc


def revoke(db: Session, user: User) -> None:
    """FR3.11: unlink the installation. GitHub projects keep their history but can't be
    scanned until GitHub is authorized again. Uninstalling the App is done on GitHub."""
    conn = connection(db, user)
    if conn is not None:
        github_connections.delete(db, conn)
        db.commit()
