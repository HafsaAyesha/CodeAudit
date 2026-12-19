"""Dashboard, findings list, details, Ignore/Reopen and exports."""

import csv
import io

from tests.conftest import login, register
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    BAD,
    GOOD,
    analysers,
    inline,
    new_version,
    scan,
    upload_project,
)

TWO_BAD = b"def run(x):\n    return eval(x)\n\n\ndef again(y):\n    return eval(y)\n"


def setup_project(client, files=None):
    project_id, repo_id = upload_project(client, files or {"app/a.py": BAD, "app/b.py": TWO_BAD})
    scan(client, project_id, ["STATIC", "SE_STANDARDS"])
    return project_id, repo_id


def items(client, project_id, **params):
    response = client.get(f"/api/projects/{project_id}/findings", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_no_completed_scan(user_client, inline):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    response = user_client.get(f"/api/projects/{project_id}/findings")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "no_completed_scan"
    dash = user_client.get(f"/api/projects/{project_id}/dashboard").json()
    assert dash["latest_scan"] is None and dash["changes"] is None


def test_list_filters_and_sorting(user_client, inline):
    project_id, _ = setup_project(user_client)
    body = items(user_client, project_id)
    assert body["total"] == 3 and body["count"] == 3
    assert body["scan"]["scan_number"] == 1 and body["is_latest"]
    assert body["facets"]["files"] == ["app/a.py", "app/b.py"]
    assert body["facets"]["categories"] == ["Security"]
    first = body["items"][0]
    assert first["rule_id"] == "CA-SEC-001" and first["rule_name"] == "Unsafe code execution"
    assert first["first_scan_number"] == 1
    assert len(items(user_client, project_id, file="app/b.py")["items"]) == 2
    assert len(items(user_client, project_id, file="app")["items"]) == 3
    assert items(user_client, project_id, severity="LOW")["count"] == 0
    assert items(user_client, project_id, analyser="SE_STANDARDS")["count"] == 0
    by_file = items(user_client, project_id, sort="file", order="desc")["items"]
    assert [i["file_path"] for i in by_file] == ["app/b.py", "app/b.py", "app/a.py"]
    assert [i["line_start"] for i in by_file][:2] == [6, 2]
    bad_sort = user_client.get(f"/api/projects/{project_id}/findings", params={"sort": "x"})
    assert bad_sort.status_code == 422


def test_ignore_and_reopen(user_client, inline):
    project_id, _ = setup_project(user_client)
    ids = [i["id"] for i in items(user_client, project_id)["items"][:2]]
    response = user_client.post(
        f"/api/projects/{project_id}/findings/status",
        json={"finding_ids": ids, "status": "IGNORED"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["message"] == "2 findings ignored."
    assert items(user_client, project_id, status="OPEN")["count"] == 1
    assert items(user_client, project_id, status="IGNORED")["count"] == 2
    # Ignoring again is refused; only Ignored findings can be reopened.
    again = user_client.post(
        f"/api/projects/{project_id}/findings/status",
        json={"finding_ids": ids, "status": "IGNORED"},
    )
    assert again.status_code == 409
    # Ignored stays Ignored in the next scan, and Open counts exclude it.
    scan(user_client, project_id, ["STATIC"])
    assert items(user_client, project_id, status="IGNORED")["count"] == 2
    dash = user_client.get(f"/api/projects/{project_id}/dashboard").json()
    assert dash["open_by_severity"]["CRITICAL"] == 1
    reopen = user_client.post(
        f"/api/projects/{project_id}/findings/status",
        json={"finding_ids": ids[:1], "status": "OPEN"},
    )
    assert reopen.json()["message"] == "1 finding reopened."
    fixed = user_client.post(
        f"/api/projects/{project_id}/findings/status",
        json={"finding_ids": ids[:1], "status": "FIXED"},
    )
    assert fixed.status_code == 422


def test_fixed_findings_appear_in_the_scan_that_fixed_them(user_client, inline):
    project_id, repo_id = setup_project(user_client)
    new_version(user_client, repo_id, {"app/a.py": GOOD, "app/b.py": TWO_BAD})
    scan(user_client, project_id, ["STATIC"])
    latest = items(user_client, project_id)
    assert latest["scan"]["scan_number"] == 2
    fixed = [i for i in latest["items"] if i["status"] == "FIXED"]
    assert len(fixed) == 1 and fixed[0]["fixed_in_scan_number"] == 2
    first = items(user_client, project_id, scan=1)
    assert first["count"] == 3 and not first["is_latest"]
    assert [s["scan_number"] for s in latest["scans"]] == [2, 1]
    dash = user_client.get(f"/api/projects/{project_id}/dashboard").json()
    assert dash["changes"] == {
        "scan_number": 2,
        "compared_with": {"scan_number": 1, "scan_type": "FULL"},
        "new": 0,
        "fixed": 1,
    }
    assert dash["open_by_severity"]["CRITICAL"] == 2
    assert dash["open_by_analyser"]["STATIC"] == 2
    assert [s["scan_number"] for s in dash["recent_scans"]] == [2, 1]


def test_finding_detail(user_client, inline):
    project_id, _ = setup_project(user_client)
    finding = items(user_client, project_id, file="app/a.py")["items"][0]
    detail = user_client.get(f"/api/projects/{project_id}/findings/{finding['id']}").json()
    assert detail["rule_description"].startswith("eval, exec or compile")
    assert detail["evidence"]["snippet"]["code"].endswith("return eval(x)")
    assert detail["first_scan_number"] == 1 and detail["last_scan_number"] == 1
    missing = user_client.get(
        f"/api/projects/{project_id}/findings/00000000-0000-0000-0000-000000000000"
    )
    assert missing.status_code == 404


def export(client, project_id, content, fmt, **params):
    return client.get(
        f"/api/projects/{project_id}/exports",
        params={"content": content, "format": fmt, **params},
    )


def test_exports(user_client, inline):
    project_id, _ = setup_project(user_client)
    response = export(user_client, project_id, "findings", "csv", file="app/b.py")
    assert response.status_code == 200
    assert (
        'filename="codeaudit-inventory-api-scan1-findings.csv"'
        in response.headers["content-disposition"]
    )
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert len(rows) == 2
    assert rows[0]["project"] == "inventory-api" and rows[0]["scan_number"] == "1"
    assert rows[0]["revision"] == "v1" and rows[0]["generated_at"]
    assert rows[0]["rule_id"] == "CA-SEC-001"

    data = export(user_client, project_id, "findings", "json").json()
    assert data["project"] == "inventory-api" and len(data["findings"]) == 3

    quality = export(user_client, project_id, "quality", "json").json()
    assert quality["rules"] == [
        {
            "rule_id": "CA-SEC-001",
            "rule_name": "Unsafe code execution",
            "category": "Security",
            "analyser": "STATIC",
            "open": 3,
            "ignored": 0,
            "fixed": 0,
        }
    ]
    assert quality["files"][0] == {
        "file_path": "app/b.py",
        "CRITICAL": 2,
        "HIGH": 0,
        "MEDIUM": 0,
        "LOW": 0,
        "open": 2,
    }

    summary = list(
        csv.DictReader(io.StringIO(export(user_client, project_id, "summary", "csv").text))
    )
    metrics = {r["metric"]: r["value"] for r in summary}
    assert metrics["open_critical"] == "3" and metrics["status"] == "COMPLETED"

    # E8.10: the architecture report needs the architecture check.
    arch = export(user_client, project_id, "architecture", "json")
    assert arch.status_code == 409
    assert export(user_client, project_id, "nope", "csv").status_code == 422


def test_architecture_export_when_it_ran(user_client, inline):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id, ["STATIC"])
    assert items(user_client, project_id)["architecture_ran"] is False


def test_csv_cells_cannot_be_formulas(user_client, inline, db):
    project_id, _ = setup_project(user_client)
    from app.persistence.database.models import Finding

    row = db.query(Finding).first()
    row.message = '=HYPERLINK("http://evil")'
    db.commit()
    text = export(user_client, project_id, "findings", "csv").text
    assert "'=HYPERLINK" in text


def test_findings_are_private(user_client, client, inline):
    project_id, _ = setup_project(user_client)
    finding = items(user_client, project_id)["items"][0]
    user_client.post("/api/auth/logout")
    register(client, "other@example.com")
    login(client, "other@example.com")
    for path in ("findings", "dashboard", f"findings/{finding['id']}"):
        assert client.get(f"/api/projects/{project_id}/{path}").status_code == 404
    response = client.post(
        f"/api/projects/{project_id}/findings/status",
        json={"finding_ids": [finding["id"]], "status": "IGNORED"},
    )
    assert response.status_code == 404
    assert export(client, project_id, "findings", "csv").status_code == 404
