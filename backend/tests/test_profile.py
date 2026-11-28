from sqlalchemy import func, select

from app.models import User, UserSession
from tests.conftest import PASSWORD, login, register


def test_update_name_without_password(user_client):
    response = user_client.put(
        "/api/me", json={"full_name": "Sara A.", "email": "sara@example.com"}
    )
    assert response.status_code == 200
    assert response.json()["full_name"] == "Sara A."


def test_changing_email_requires_current_password(user_client):
    body = {"full_name": "Sara", "email": "new@example.com"}
    assert user_client.put("/api/me", json=body).status_code == 400
    wrong = user_client.put("/api/me", json={**body, "current_password": "Wrong1234"})
    assert wrong.status_code == 400
    ok = user_client.put("/api/me", json={**body, "current_password": PASSWORD})
    assert ok.status_code == 200 and ok.json()["email"] == "new@example.com"


def test_changing_email_to_a_taken_one_fails(user_client, client):
    register(client, email="other@example.com")
    response = user_client.put(
        "/api/me",
        json={"full_name": "Sara", "email": "other@example.com", "current_password": PASSWORD},
    )
    assert response.status_code == 409


def test_change_password_rules(user_client):
    def change(current, new):
        return user_client.post(
            "/api/me/password",
            json={"current_password": current, "new_password": new, "confirm_password": new},
        )

    assert change("Wrong1234", "NewPass456").status_code == 400
    same = change(PASSWORD, PASSWORD)
    assert same.status_code == 400 and same.json()["detail"]["code"] == "same_password"
    assert change(PASSWORD, "weak").status_code == 422
    assert change(PASSWORD, "NewPass456").status_code == 204
    assert user_client.get("/api/me").status_code == 200  # current session kept
    assert login(user_client, password="NewPass456").status_code == 200


def test_change_password_ends_other_sessions(user_client, client, db):
    from fastapi.testclient import TestClient

    from app.main import create_app

    other = TestClient(create_app())
    login(other)
    user_client.post(
        "/api/me/password",
        json={
            "current_password": PASSWORD,
            "new_password": "NewPass456",
            "confirm_password": "NewPass456",
        },
    )
    assert other.get("/api/me").status_code == 401
    assert user_client.get("/api/me").status_code == 200


def test_save_application_settings(user_client):
    response = user_client.put(
        "/api/me/settings",
        json={
            "theme": "DARK",
            "default_findings_filters": {"severity": ["CRITICAL", "HIGH"], "status": ["OPEN"]},
        },
    )
    assert response.status_code == 200
    body = user_client.get("/api/me").json()
    assert body["theme"] == "DARK"
    assert body["default_findings_filters"] == {
        "severity": ["CRITICAL", "HIGH"],
        "status": ["OPEN"],
    }


def test_invalid_theme_rejected(user_client):
    response = user_client.put(
        "/api/me/settings",
        json={"theme": "PINK", "default_findings_filters": {"severity": [], "status": []}},
    )
    assert response.status_code == 422


def test_delete_account_requires_password_and_removes_everything(user_client, db):
    assert user_client.post("/api/me/delete", json={"password": "Wrong1234"}).status_code == 400
    assert user_client.post("/api/me/delete", json={"password": PASSWORD}).status_code == 204
    assert db.scalar(select(func.count()).select_from(User)) == 0
    assert db.scalar(select(func.count()).select_from(UserSession)) == 0
    assert user_client.get("/api/me").status_code == 401
