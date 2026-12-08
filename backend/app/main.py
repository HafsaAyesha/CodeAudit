"""CodeAudit Backend API (FastAPI)."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.persistence.database.unit_of_work import open_unit_of_work
from app.presentation import exception_handlers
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
from app.presentation.dependencies import database as request_database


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
    exception_handlers.register(app)
    request_database.configure(open_unit_of_work)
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
