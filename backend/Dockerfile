# One image for both the API and the worker; the start command differs per service.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN pip install --no-cache-dir "uv>=0.11,<0.12"

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .
RUN useradd --create-home --uid 1000 codeaudit && mkdir -p /data && chown codeaudit /data
USER codeaudit
ENV PATH="/app/.venv/bin:$PATH" STORAGE_DIR=/data/storage WORKSPACE_DIR=/tmp/workspaces

EXPOSE 8000
# API (default). The worker overrides this with:
#   celery -A app.worker.celery_app worker --loglevel=info --concurrency=2
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
