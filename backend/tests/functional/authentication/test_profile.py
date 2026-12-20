from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.business.services.profile.accounts import hold_account_work_lock
from app.business.transactions import new_unit_of_work
from app.main import create_app
from app.persistence.database.models import FixSuggestion, Project, User, UserSession, Validation
from app.persistence.repositories import projects as projects_repo
from tests.conftest import PASSWORD, login, register
from tests.outside_scope.integration.test_ai_fixes import add_key, fake, fix_queued  # noqa: F401  (fixtures)
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    analysers,
    inline,
    queued,
    scan,
    upload_project,
)
from tests.outside_scope.integration.test_validation import TWO, validate_queued  # noqa: F401  (fixtures)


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
    """ATC-36."""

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
    """ATC-37."""
    assert user_client.post("/api/me/delete", json={"password": "Wrong1234"}).status_code == 400
    assert user_client.post("/api/me/delete", json={"password": PASSWORD}).status_code == 204
    assert db.scalar(select(func.count()).select_from(User)) == 0
    assert db.scalar(select(func.count()).select_from(UserSession)) == 0
    assert user_client.get("/api/me").status_code == 401


# ------------------------------------------------------------------ Phase 4 additions


def _delete(client, password=PASSWORD):
    return client.post("/api/me/delete", json={"password": password})


def _running(client) -> bool:
    response = client.get("/api/me/running-jobs")
    assert response.status_code == 200
    return response.json()["running"]


def _fix_generating(client):
    add_key(client)
    project_id, _ = upload_project(client, {"app/a.py": TWO})
    scan(client, project_id)
    items = client.get(f"/api/projects/{project_id}/findings").json()["items"]
    client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    return project_id


def test_profile_read_never_returns_secrets(user_client):
    body = user_client.get("/api/me").json()
    assert set(body) == {"id", "full_name", "email", "theme", "default_findings_filters"}


def test_profile_rejects_invalid_data(user_client):
    blank = user_client.put("/api/me", json={"full_name": "  ", "email": "sara@example.com"})
    assert blank.status_code == 422 and "full_name" in blank.json()["detail"]["fields"]
    bad = user_client.put(
        "/api/me", json={"full_name": "Sara", "email": "nope", "current_password": PASSWORD}
    )
    assert bad.status_code == 422 and "email" in bad.json()["detail"]["fields"]
    assert user_client.get("/api/me").json()["full_name"] == "Sara Ahmed"


def test_wrong_current_password_leaves_password_unchanged(user_client):
    body = {"current_password": "Wrong1234", "new_password": "NewPass456"}
    response = user_client.post("/api/me/password", json={**body, "confirm_password": "NewPass456"})
    assert response.status_code == 400
    assert response.json()["detail"]["fields"]["current_password"]
    assert login(user_client).status_code == 200
    assert login(user_client, password="NewPass456").status_code == 401


def test_settings_persist_across_a_new_login(user_client):
    user_client.put(
        "/api/me/settings",
        json={"theme": "SYSTEM", "default_findings_filters": {"severity": ["LOW"], "status": []}},
    )
    fresh = TestClient(create_app())
    login(fresh)
    body = fresh.get("/api/me").json()
    assert body["theme"] == "SYSTEM"
    assert body["default_findings_filters"] == {"severity": ["LOW"], "status": []}


def test_invalid_findings_filter_rejected(user_client):
    response = user_client.put(
        "/api/me/settings",
        json={"theme": "LIGHT", "default_findings_filters": {"severity": ["URGENT"], "status": []}},
    )
    assert response.status_code == 422


def test_profile_and_settings_changes_stay_with_their_user(user_client):
    other = TestClient(create_app())
    register(other, email="omar@example.com")
    login(other, email="omar@example.com")
    user_client.put("/api/me", json={"full_name": "Sara A.", "email": "sara@example.com"})
    user_client.put(
        "/api/me/settings",
        json={"theme": "DARK", "default_findings_filters": {"severity": [], "status": []}},
    )
    body = other.get("/api/me").json()
    assert body["email"] == "omar@example.com"
    assert body["full_name"] == "Sara Ahmed" and body["theme"] == "LIGHT"


def test_deleting_one_account_keeps_other_accounts(user_client, db):
    other = TestClient(create_app())
    register(other, email="omar@example.com")
    login(other, email="omar@example.com")
    assert _delete(user_client).status_code == 204
    assert other.get("/api/me").json()["email"] == "omar@example.com"
    assert db.scalar(select(func.count()).select_from(User)) == 1


def test_deleting_an_account_ends_all_its_sessions(user_client):
    second = TestClient(create_app())
    login(second)
    assert _delete(user_client).status_code == 204
    assert second.get("/api/me").status_code == 401
    assert login(second).status_code == 401  # the account is gone


def test_deletion_removes_projects(user_client, analysers, db):
    upload_project(user_client, {"app/a.py": TWO})
    assert _delete(user_client).status_code == 204
    assert db.scalar(select(func.count()).select_from(Project)) == 0


def test_no_running_work_allows_deletion(user_client):
    assert _running(user_client) is False


def test_running_scan_blocks_deletion(user_client, queued):
    project_id, _ = upload_project(user_client, {"app/a.py": TWO})
    user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert _running(user_client) is True
    response = _delete(user_client)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "work_running"


def test_generating_fix_blocks_deletion(user_client, fake, inline, fix_queued, db):
    _fix_generating(user_client)
    assert db.scalar(select(FixSuggestion.status)) == "GENERATING"
    assert _running(user_client) is True
    assert _delete(user_client).status_code == 409
    assert user_client.get("/api/me").status_code == 200


def test_stale_generating_fix_does_not_block_deletion(user_client, fake, inline, fix_queued, db):
    _fix_generating(user_client)
    db.execute(update(FixSuggestion).values(updated_at=datetime.now(UTC) - timedelta(days=1)))
    db.commit()
    assert _running(user_client) is False
    assert _delete(user_client).status_code == 204


def test_running_validation_blocks_deletion(user_client, inline, db):
    project_id, _ = upload_project(user_client, {"app/a.py": TWO})
    scan_id = scan(user_client, project_id)["id"]
    assert _running(user_client) is False  # the scan has finished
    db.add(Validation(project_id=project_id, scan_id=scan_id, status="RUNNING"))
    db.commit()
    assert _running(user_client) is True
    assert _delete(user_client).status_code == 409


def test_pull_request_creation_blocks_deletion(user_client):
    user_id = user_client.get("/api/me").json()["id"]
    session = new_unit_of_work()
    try:
        hold_account_work_lock(session, user_id)  # as create_pull_request does
        assert _running(user_client) is True
        assert _delete(user_client).status_code == 409
    finally:
        session.rollback()  # the lock ends with the transaction
        session.close()
    assert _running(user_client) is False


def test_running_work_is_checked_before_the_password(user_client, queued):
    project_id, _ = upload_project(user_client, {"app/a.py": TWO})
    user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    response = _delete(user_client, password="Wrong1234")
    assert response.json()["detail"]["code"] == "work_running"


def test_another_users_running_work_does_not_block_deletion(user_client, queued):
    other = TestClient(create_app())
    register(other, email="omar@example.com")
    login(other, email="omar@example.com")
    project_id, _ = upload_project(other, {"app/a.py": TWO})
    other.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert _running(other) is True
    assert _running(user_client) is False
    assert _delete(user_client).status_code == 204


def test_account_endpoints_need_a_session(client):
    assert client.get("/api/me/running-jobs").status_code == 401
    assert client.post("/api/me/delete", json={"password": PASSWORD}).status_code == 401


def test_pull_request_after_a_finished_deletion_stops(user_client, analysers):
    """A PR request that waited on the lock while the account was deleted does nothing."""
    import pytest

    from app.business.exceptions import BusinessError, ErrorKind
    from app.business.services.fixes import deliveries

    project_id, _ = upload_project(user_client, {"app/a.py": TWO})
    session = new_unit_of_work()
    try:
        project = projects_repo.get(session, project_id)
        project.source_type = "GITHUB"  # only GitHub projects get PRs (not saved)
        assert _delete(user_client).status_code == 204
        with pytest.raises(BusinessError) as caught:
            deliveries.create_pull_request(session, project, "fix-branch", "Fixes")
        assert caught.value.kind == ErrorKind.NOT_FOUND
    finally:
        session.rollback()
        session.close()
