import os

os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://codeaudit:codeaudit@localhost:5432/codeaudit_test"
)
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("STORAGE_DIR", "/tmp/codeaudit-test/storage")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.main import create_app  # noqa: E402
from app.persistence.database.models import Base  # noqa: E402
from app.persistence.database.session import get_engine, get_sessionmaker  # noqa: E402
from app.persistence.github import client as github_client  # noqa: E402

PASSWORD = "Secret123"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture(autouse=True)
def _no_real_github_waits(monkeypatch):
    """GitHub retries (M6 Phase 5A) wait before retrying; tests don't wait for real.
    Tests that check the waits replace ``_sleep`` themselves."""
    monkeypatch.setattr(github_client, "_sleep", lambda seconds: None)


@pytest.fixture(autouse=True)
def _clean_tables():
    yield
    tables = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    if tables:
        with get_engine().begin() as conn:
            conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def db():
    session = get_sessionmaker()()
    yield session
    session.close()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture
def outbox(monkeypatch):
    """Capture outgoing emails instead of sending them."""
    sent: list[dict[str, str]] = []

    def fake_send(to: str, subject: str, body: str) -> None:
        sent.append({"to": to, "subject": subject, "body": body})

    monkeypatch.setattr("app.business.services.authentication.auth.send_email", fake_send)
    return sent


def register(client: TestClient, email: str = "sara@example.com", password: str = PASSWORD):
    """Register and mark the email verified, as if the emailed code had been entered.
    Tests of the verification step itself use ``register_unverified``."""
    response = register_unverified(client, email, password)
    if response.status_code == 201:
        with get_engine().begin() as conn:
            conn.execute(
                text("UPDATE users SET email_verified_at = now() WHERE email = :e"),
                {"e": email.lower()},
            )
    return response


def register_unverified(
    client: TestClient, email: str = "sara@example.com", password: str = PASSWORD
):
    return client.post(
        "/api/auth/register",
        json={
            "full_name": "Sara Ahmed",
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )


def login(client: TestClient, email: str = "sara@example.com", password: str = PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


@pytest.fixture
def user_client(client: TestClient) -> TestClient:
    """A client with a registered, logged-in user."""
    assert register(client).status_code == 201
    assert login(client).status_code == 200
    return client
