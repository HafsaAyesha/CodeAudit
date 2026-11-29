"""GitHub App authorization and repository listing (MK3.2, FR3.7 to FR3.15)."""

import secrets
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import current_user, get_auth
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.models import GitHubConnection, User
from app.services import github
from app.services.github import GitHubError, GitHubNotConfigured
from app.services.repositories import github_projects_by_repo

router = APIRouter(prefix="/github", tags=["github"])

STATE_COOKIE = "codeaudit_gh_state"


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


def _connection_out(conn: GitHubConnection | None) -> ConnectionOut:
    settings = get_settings()
    out = ConnectionOut(
        configured=settings.github_configured, connected=False, permissions=github.PERMISSIONS
    )
    if conn is None:
        return out
    installation = github.Installation(conn.installation_id, conn.account_login, conn.account_type)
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
            "manage_url": github.installation_settings_url(installation, conn.installation_id),
        }
    )


def _connection(db: Session, user: User) -> GitHubConnection | None:
    return db.query(GitHubConnection).filter_by(user_id=user.id).one_or_none()


def _require_connection(db: Session, user: User) -> GitHubConnection:
    conn = _connection(db, user)
    if conn is None:
        raise ApiError(409, "github_not_connected", "Connect GitHub first.")
    if conn.status == "INVALID":
        raise ApiError(409, "github_invalid", "GitHub authorization required.")
    return conn


def _github_failure(db: Session, conn: GitHubConnection, exc: GitHubError) -> ApiError:
    """E3.16: an auth failure means the App was uninstalled or access was revoked."""
    if exc.auth_failed:
        conn.status = "INVALID"
        db.commit()
    return github.api_error(exc)


@router.get("/connection", response_model=ConnectionOut)
def get_connection(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _connection_out(_connection(db, user))


@router.post("/connect")
def start_connect(user: User = Depends(current_user)):
    """E3.12: returns the GitHub URL to send the browser to, and sets a CSRF state cookie."""
    settings = get_settings()
    if not settings.github_configured:
        raise ApiError(503, "github_not_configured", "GitHub integration is not configured.")
    state = secrets.token_urlsafe(24)
    response = JSONResponse({"url": github.install_url(state)})
    _set_state_cookie(response, f"{user.id}:{state}")
    return response


def _set_state_cookie(response: Response, value: str) -> None:
    response.set_cookie(
        STATE_COOKIE,
        value,
        max_age=15 * 60,
        httponly=True,
        secure=get_settings().is_production,
        samesite="lax",
        path="/api/github",
    )


def _back_to_settings(**params: str) -> RedirectResponse:
    settings = get_settings()
    url = f"{settings.frontend_url.rstrip('/')}/settings/github"
    if params:
        url += "?" + urlencode(params)
    response = RedirectResponse(url, status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/api/github")
    return response


@router.get("/callback")
def callback(
    request: Request,
    state: str | None = None,
    code: str | None = None,
    installation_id: int | None = None,
    setup_action: str | None = None,
    db: Session = Depends(get_db),
):
    """GitHub redirects here after the App is installed (or authorized).

    The installation id in the URL is not trusted on its own: it is linked only if GitHub
    confirms, with the user's own OAuth token, that this GitHub user can access it.
    """
    settings = get_settings()
    try:
        user = get_auth(request, db).user
    except ApiError:
        return RedirectResponse(f"{settings.frontend_url.rstrip('/')}/login", status_code=303)

    # Cookie: "<user id>:<state>", plus ":<installation id>" once GitHub has named one.
    parts = request.cookies.get(STATE_COOKIE, "").split(":") + ["", "", ""]
    expected_user, expected_state, pending_installation = parts[:3]
    if not state:
        return _back_to_settings(error="GitHub authorization was not completed.")
    if not secrets.compare_digest(f"{expected_user}:{expected_state}", f"{user.id}:{state}"):
        return _back_to_settings(error="GitHub authorization could not be verified. Try again.")
    if setup_action == "request":
        # An organization member asked an owner to approve the install; nothing to link yet.
        return _back_to_settings(error="GitHub authorization was not completed.")
    if installation_id is None and pending_installation.isdigit():
        installation_id = int(pending_installation)
    if not code:
        if installation_id:
            # Installed without the OAuth step: ask GitHub to authorize the user. The
            # installation id is kept in the state cookie so the right one is linked after.
            response = RedirectResponse(github.authorize_url(state), status_code=303)
            _set_state_cookie(response, f"{user.id}:{state}:{installation_id}")
            return response
        return _back_to_settings(error="GitHub authorization was not completed.")
    try:
        user_token = github.exchange_user_code(code)
        available = github.user_installation_ids(user_token)
        if installation_id is None:
            if not available:
                return RedirectResponse(github.install_url(state), status_code=303)
            installation_id = min(available)
        elif installation_id not in available:
            return _back_to_settings(error="That GitHub installation is not available to you.")
        installation = github.get_installation(installation_id)
        repos = github.list_repositories(installation_id)
    except GitHubNotConfigured:
        return _back_to_settings(error="GitHub integration is not configured.")
    except GitHubError as exc:
        return _back_to_settings(error=str(exc))

    conn = _connection(db, user) or GitHubConnection(user_id=user.id)
    conn.installation_id = installation.id
    conn.account_login = installation.account_login
    conn.account_type = installation.account_type
    conn.status = "CONNECTED"
    conn.repository_count = len(repos)
    conn.connected_at = github.utcnow()
    conn.last_refreshed_at = github.utcnow()
    db.add(conn)
    db.commit()
    return _back_to_settings(connected="1")


@router.get("/repositories", response_model=RepoListOut)
def repositories(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """FR3.12 / FR3.14: always reloaded from GitHub (no webhooks)."""
    conn = _require_connection(db, user)
    try:
        repos = github.list_repositories(conn.installation_id)
    except GitHubError as exc:
        raise _github_failure(db, conn, exc) from exc
    conn.repository_count = len(repos)
    conn.last_refreshed_at = github.utcnow()
    db.commit()
    projects = github_projects_by_repo(db, user.id)
    return RepoListOut(
        repositories=[RepoOut(**r.__dict__, project=projects.get(r.id)) for r in repos],
        last_refreshed_at=conn.last_refreshed_at.isoformat(),
    )


@router.get("/repositories/{owner}/{repo}/branches")
def branches(
    owner: str, repo: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, list[str]]:
    conn = _require_connection(db, user)
    try:
        found = github.ensure_repository(conn.installation_id, f"{owner}/{repo}")
        return {"branches": github.list_branches(conn.installation_id, found.full_name)}
    except GitHubError as exc:
        raise _github_failure(db, conn, exc) from exc


@router.delete("/connection", status_code=204)
def revoke(user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    """FR3.11: unlink the installation. GitHub projects keep their history but cannot be
    scanned until GitHub is authorized again. Uninstalling the App is done on GitHub."""
    conn = _connection(db, user)
    if conn is not None:
        db.delete(conn)
        db.commit()
