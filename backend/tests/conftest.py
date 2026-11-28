import os

os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://codeaudit:codeaudit@localhost:5432/codeaudit_test"
)
os.environ.setdefault("ENVIRONMENT", "test")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())
