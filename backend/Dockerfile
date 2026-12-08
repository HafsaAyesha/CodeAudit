# One image for both the API and the worker; the start command differs per service.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN pip install --no-cache-dir "uv>=0.11,<0.12"

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# The ML Defect Classifier needs PyTorch and Transformers. They are left out by default
# because the classifier is off until a trained model is installed. Build with
# --build-arg WITH_ML=1 to add the CPU-only PyTorch build (much smaller than the CUDA one).
ARG WITH_ML=0
RUN if [ "$WITH_ML" = "1" ]; then \
      uv pip install --python .venv/bin/python --index-url https://download.pytorch.org/whl/cpu "torch>=2.5" && \
      uv pip install --python .venv/bin/python "transformers>=4.46"; \
    fi

COPY . .
RUN useradd --create-home --uid 1000 codeaudit && mkdir -p /data && chown codeaudit /data
USER codeaudit
ENV PATH="/app/.venv/bin:$PATH" STORAGE_DIR=/data/storage WORKSPACE_DIR=/tmp/workspaces

EXPOSE 8000
# API (default). The worker overrides this with:
#   celery -A app.workers.celery_app worker --loglevel=info --concurrency=2
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
