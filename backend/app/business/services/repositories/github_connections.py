"""GitHub App connection rules (FR3.7 to FR3.15, E3.11 to E3.16; MK3.2).

The GitHub REST calls live in app.persistence.github.client; the connection row in
app.persistence.repositories.github_connections. This service joins them under Module 1's rules.
"""

from dataclasses import dataclass

from app.business.entities import GitHubConnection, Project, User
from app.business.exceptions import BusinessError, ErrorKind
from app.business.transactions import UnitOfWork
from app.persistence.github import client as github
from app.persistence.github.client import GitHubError, RepositoryNotAccessible
from app.persistence.repositories import github_connections
from app.persistence.repositories.projects import github_projects_by_repo

PERMISSIONS = github.PERMISSIONS  # FR3.7: what the App asks for, shown on MK3.2
install_url = github.install_url  # FR3.1: start the App install with a CSRF state
authorize_url = github.authorize_url  # FR3.2: user authorization when no installation came back


def check_app_key() -> None:
    """Fails before the user is sent to GitHub if this server can't act as the App."""
    try:
        github.app_jwt()
    except github.GitHubNotConfigured as exc:
        raise BusinessError(ErrorKind.UNAVAILABLE, "github_not_configured", str(exc)) from None


def manage_url(conn: GitHubConnection) -> str:
    """FR3.10: the installation settings page on GitHub."""
    installation = github.Installation(conn.installation_id, conn.account_login, conn.account_type)
    return github.installation_settings_url(installation, conn.installation_id)


def connection(uow: UnitOfWork, user: User) -> GitHubConnection | None:
    return github_connections.for_user(uow, user.id)


def require_connection(uow: UnitOfWork, user: User) -> GitHubConnection:
    conn = connection(uow, user)
    if conn is None:
        raise BusinessError(ErrorKind.CONFLICT, "github_not_connected", "Connect GitHub first.")
    if conn.status == "INVALID":
        raise BusinessError(ErrorKind.CONFLICT, "github_invalid", "GitHub authorization required.")
    return conn


def mark_invalid_on_auth_failure(uow: UnitOfWork, conn: GitHubConnection, exc: GitHubError) -> None:
    """E3.16: an auth failure means the App was uninstalled or access was revoked."""
    if exc.auth_failed:
        conn.status = "INVALID"
        github_connections.save(uow, conn)
        uow.commit()


def failure(uow: UnitOfWork, conn: GitHubConnection, exc: GitHubError) -> BusinessError:
    """The API error for a failed GitHub call, after recording an auth failure."""
    mark_invalid_on_auth_failure(uow, conn, exc)
    return api_error(exc)


def api_error(exc: GitHubError) -> BusinessError:
    """The error for a failed GitHub call. Callers mark the connection INVALID first when
    `exc.auth_failed` (E3.16)."""
    if isinstance(exc, RepositoryNotAccessible):
        return BusinessError(ErrorKind.CONFLICT, "repository_not_accessible", str(exc))
    if exc.auth_failed:
        return BusinessError(ErrorKind.CONFLICT, "github_invalid", "GitHub authorization required.")
    return BusinessError(ErrorKind.UPSTREAM_ERROR, "github_error", str(exc))


@dataclass
class LinkResult:
    """Outcome of the callback's GitHub check.

    ``linked`` with no ``list_error``: connected and the repositories counted. ``linked`` with
    ``list_error``: connected, but the repository list couldn't be read (Sequence 3.14,
    messages 24 to 26); the user is told to use Refresh. ``install_needed`` or ``error`` on
    their own: nothing is connected.
    """

    linked: bool = False
    install_needed: bool = False  # the user has no installation yet: send them to install
    error: str | None = None
    list_error: str | None = None


LIST_FAILED = (
    "GitHub is connected, but the repository list could not be loaded. Use Refresh to try again."
)


def link_installation(
    uow: UnitOfWork, user: User, code: str, installation_id: int | None
) -> LinkResult:
    """E3.12: link the installation only if GitHub confirms, with the user's own OAuth token,
    that this GitHub user can access it. The id from the URL is never trusted on its own.

    Sequence 3.14: the confirmed connection is saved first, then the repositories are listed.
    A list failure keeps the connection (the user can Refresh), except an authorization
    failure, which marks it INVALID (E3.16)."""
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
    except github.GitHubNotConfigured as exc:
        return LinkResult(error=str(exc))
    except GitHubError as exc:
        return LinkResult(error=str(exc))

    conn = connection(uow, user) or GitHubConnection(user_id=user.id)
    conn.installation_id = installation.id
    conn.account_login = installation.account_login
    conn.account_type = installation.account_type
    conn.status = "CONNECTED"
    conn.repository_count = None
    conn.connected_at = github.utcnow()
    conn.last_refreshed_at = None
    github_connections.save(uow, conn)
    uow.commit()

    try:
        repos = github.list_repositories(installation.id)
    except GitHubError as exc:
        if exc.auth_failed:
            mark_invalid_on_auth_failure(uow, conn, exc)
            return LinkResult(error=str(exc))
        return LinkResult(linked=True, list_error=LIST_FAILED)
    conn.repository_count = len(repos)
    conn.last_refreshed_at = github.utcnow()
    github_connections.save(uow, conn)
    uow.commit()
    return LinkResult(linked=True)


def refresh_repositories(
    uow: UnitOfWork, user: User
) -> tuple[list[github.Repo], dict[int, str], GitHubConnection]:
    """FR3.12, FR3.14: always reloaded from GitHub (no webhooks). Returns the repositories,
    the user's project name per repository id ("In project") and the updated connection."""
    conn = require_connection(uow, user)
    try:
        repos = github.list_repositories(conn.installation_id)
    except GitHubError as exc:
        raise failure(uow, conn, exc) from exc
    conn.repository_count = len(repos)
    conn.last_refreshed_at = github.utcnow()
    github_connections.save(uow, conn)
    uow.commit()
    return repos, github_projects_by_repo(uow, user.id), conn


def branches(uow: UnitOfWork, user: User, full_name: str) -> list[str]:
    conn = require_connection(uow, user)
    try:
        found = github.ensure_repository(conn.installation_id, full_name)
        return github.list_branches(conn.installation_id, found.full_name)
    except GitHubError as exc:
        raise failure(uow, conn, exc) from exc


def open_pull_requests(uow: UnitOfWork, project: Project) -> list[github.PullRequest]:
    """FR6.11: open Pull Requests whose base is the project's branch (E6.6), for M7's
    diff-aware scans. The connection and repository access are checked here, in M6."""
    if project.source_type != "GITHUB":
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Available for GitHub projects only."
        )
    conn = github_connections.for_user(uow, project.user_id)
    if conn is None or conn.status != "CONNECTED":
        raise BusinessError(ErrorKind.CONFLICT, "github_invalid", "GitHub authorization required.")
    try:
        repo = github.ensure_repository(
            conn.installation_id, project.github_repo_full_name or "", project.github_repo_id
        )
        return github.list_pull_requests(conn.installation_id, repo.full_name, project.branch or "")
    except GitHubError as exc:
        raise failure(uow, conn, exc) from exc


def revoke(uow: UnitOfWork, user: User) -> None:
    """FR3.11: unlink the installation. GitHub projects keep their history but can't be
    scanned until GitHub is authorized again. Uninstalling the App is done on GitHub."""
    conn = connection(uow, user)
    if conn is not None:
        github_connections.delete(uow, conn)
        uow.commit()
