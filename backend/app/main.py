"""CodeAudit Backend API (FastAPI)."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.presentation.api.routers import (
    ai,
    auth,
    findings,
    github,
    health,
    llm_providers,
    local_repositories,
    me,
    projects,
    scans,
    uploads,
)


def _field_name(loc: tuple) -> str:
    parts = [str(p) for p in loc if p not in ("body", "query", "path")]
    return parts[0] if parts else ""


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Return field-level messages the forms can show inline (E1.2, E2.2)."""
    fields: dict[str, str] = {}
    for err in exc.errors():
        msg = str(err.get("msg", "Invalid value")).removeprefix("Value error, ")
        name = _field_name(tuple(err.get("loc", ())))
        if not name and "match" in msg:
            name = "confirm_password"
        if err.get("type") == "value_error" and "email" in name:
            msg = "Please enter a valid email address."
        fields.setdefault(name or "form", msg)
    return JSONResponse(
        status_code=422,
        content={
            "detail": {
                "code": "validation_error",
                "message": "Please correct the highlighted fields.",
                "fields": fields,
            }
        },
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if get_settings().migrate_on_startup:
        from app.persistence.database.migrate import upgrade_to_head

        await run_in_threadpool(upgrade_to_head)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        lifespan=lifespan,
        title="CodeAudit API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    for router in (
        health.router,
        auth.router,
        me.router,
        llm_providers.router,
        github.router,
        local_repositories.router,
        projects.router,
        scans.router,
        findings.router,
        ai.router,
        uploads.router,
    ):
        app.include_router(router, prefix="/api")
    return app


app = create_app()
