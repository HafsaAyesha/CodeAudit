"""GitHub App authorization and repository listing (MK3.2, FR3.7 to FR3.15)."""

import logging
import secrets
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from app.business.entities import User
from app.business.exceptions import BusinessError, ErrorKind
from app.business.services.repositories import github_connections
from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.presentation.api.schemas.github import ConnectionOut, RepoListOut, RepoOut
from app.presentation.dependencies.auth import current_user, get_auth
from app.presentation.dependencies.database import get_uow

router = APIRouter(prefix="/github", tags=["github"])

STATE_COOKIE = "codeaudit_gh_state"
CALLBACK_FAILED = "GitHub authorization could not be completed. Try again."
logger = logging.getLogger(__name__)


@router.get("/connection", response_model=ConnectionOut)
def get_connection(user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)):
    conn = github_connections.connection(uow, user)
    return ConnectionOut.from_connection(
        conn,
        configured=get_settings().github_configured,
        permissions=github_connections.PERMISSIONS,
        manage_url=github_connections.manage_url(conn) if conn else None,
    )


@router.post("/connect")
def start_connect(user: User = Depends(current_user)):
    """E3.12: returns the GitHub URL to send the browser to, and sets a CSRF state cookie."""
    settings = get_settings()
    if not settings.github_configured:
        raise BusinessError(
            ErrorKind.UNAVAILABLE, "github_not_configured", "GitHub integration is not configured."
        )
    github_connections.check_app_key()
    state = secrets.token_urlsafe(24)
    response = JSONResponse({"url": github_connections.install_url(state)})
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
    uow: UnitOfWork = Depends(get_uow),
):
    """GitHub redirects here after the App is installed (or authorized).

    The installation id in the URL is not trusted on its own: it is linked only if GitHub
    confirms, with the user's own OAuth token, that this GitHub user can access it.
    """
    settings = get_settings()
    try:
        user = get_auth(request, uow).user
    except BusinessError:
        return RedirectResponse(f"{settings.frontend_url.rstrip('/')}/login", status_code=303)

    # Cookie: "<user id>:<state>", plus ":<installation id>" once GitHub has named one.
    parts = request.cookies.get(STATE_COOKIE, "").split(":") + ["", "", ""]
    expected_user, expected_state, pending_installation = parts[:3]
    if not state and setup_action in ("update", "install"):
        # The user changed repository access, or installed the App, from GitHub's own pages
        # (FR3.10) rather than from CodeAudit's button, so there is no state. The same
        # installation: nothing to link, the list is always reloaded from GitHub (FR3.12).
        current = github_connections.connection(uow, user)
        if installation_id is None or (current and current.installation_id == installation_id):
            return _back_to_settings(updated="1")
        # Another installation (another account, or a reinstall): start the normal OAuth
        # step with a fresh state, so it is linked only after GitHub confirms, with the
        # user's own token, that this GitHub user can access it (E3.12).
        fresh = secrets.token_urlsafe(24)
        response = RedirectResponse(github_connections.authorize_url(fresh), status_code=303)
        _set_state_cookie(response, f"{user.id}:{fresh}:{installation_id}")
        return response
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
            response = RedirectResponse(github_connections.authorize_url(state), status_code=303)
            _set_state_cookie(response, f"{user.id}:{state}:{installation_id}")
            return response
        return _back_to_settings(error="GitHub authorization was not completed.")
    try:
        result = github_connections.link_installation(uow, user, code, installation_id)
    except Exception:
        # Never a bare 500 page: the user gets a message and can try again. The traceback
        # (no tokens: they are never part of an exception message here) goes to the log.
        logger.exception("GitHub callback failed for user %s", user.id)
        uow.rollback()
        return _back_to_settings(error=CALLBACK_FAILED)
    if result.install_needed:
        return RedirectResponse(github_connections.install_url(state), status_code=303)
    if result.error:
        return _back_to_settings(error=result.error)
    if result.list_error:
        return _back_to_settings(connected="1", error=result.list_error)
    return _back_to_settings(connected="1")


@router.get("/repositories", response_model=RepoListOut)
def repositories(user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)):
    """FR3.12 / FR3.14: always reloaded from GitHub (no webhooks)."""
    repos, projects, conn = github_connections.refresh_repositories(uow, user)
    assert conn.last_refreshed_at is not None
    return RepoListOut(
        repositories=[RepoOut(**r.__dict__, project=projects.get(r.id)) for r in repos],
        last_refreshed_at=conn.last_refreshed_at.isoformat(),
    )


@router.get("/repositories/{owner}/{repo}/branches")
def branches(
    owner: str, repo: str, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
) -> dict[str, list[str]]:
    return {"branches": github_connections.branches(uow, user, f"{owner}/{repo}")}


@router.delete("/connection", status_code=204)
def revoke(user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)) -> None:
    """FR3.11: unlink the installation. GitHub projects keep their history but cannot be
    scanned until GitHub is authorized again."""
    github_connections.revoke(uow, user)
