"""
Milestone 3 Task 3 Integration Tests:
- CSV & JSON Response Exports (with Content-Disposition, real field labels, version filtering, JWT auth)
- Individual Response View (GET /responses/{id})
- Bulk Response Deletion (POST /forms/{id}/responses/bulk-delete & DELETE /responses) + AuditLog persistence
- Response Retention Policy & Auto-Archiving (PATCH /forms/{id}/retention & POST /forms/{id}/retention/apply)
"""
import csv
import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from app.db.session import SessionLocal
from app.models.audit_log import AuditLog
from app.models.submission import Submission


def _register_and_login(client: TestClient, suffix: str) -> dict:
    """Register a fresh test user and return Authorization header dict."""
    email = f"m3t3_{suffix}_{uuid.uuid4().hex[:6]}@example.com"
    password = "StrongPassword123!"
    signup_res = client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": password, "full_name": f"M3T3 Owner {suffix}"}
    )
    assert signup_res.status_code == 201
    signin_res = client.post(
        "/api/v1/auth/signin",
        json={"email": email, "password": password}
    )
    assert signin_res.status_code == 200
    token = signin_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _create_published_sample_form(client: TestClient, headers: dict, title: str):
    """Create a form with Name, Email, and Experience fields, publish v1, and return IDs + slug."""
    form_res = client.post(
        "/api/v1/forms",
        json={"title": title, "description": "Milestone 3 Task 3 test form"},
        headers=headers
    )
    assert form_res.status_code == 201
    form_id = form_res.json()["id"]

    f_name = client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Name", "field_type": "text", "is_required": True},
        headers=headers
    ).json()["id"]
    f_email = client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Email", "field_type": "email", "is_required": True},
        headers=headers
    ).json()["id"]
    f_exp = client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Experience",
            "field_type": "dropdown",
            "is_required": True,
            "options": [
                {"label": "Yes", "value": "Yes", "order_index": 0},
                {"label": "No", "value": "No", "order_index": 1},
            ],
        },
        headers=headers
    ).json()["id"]

    pub_res = client.post(f"/api/v1/forms/{form_id}/publish", headers=headers)
    assert pub_res.status_code == 200
    v1_id = pub_res.json()["version_id"]

    link_res = client.post(f"/api/v1/forms/{form_id}/generate-link", headers=headers)
    assert link_res.status_code == 200
    slug = link_res.json()["shareable_slug"]

    return {
        "form_id": form_id,
        "v1_id": v1_id,
        "slug": slug,
        "fields_v1": {"Name": f_name, "Email": f_email, "Experience": f_exp},
    }


def test_export_csv_and_json_with_version_filter_and_auth(live_client: TestClient):
    """
    Verify CSV/JSON export headers match actual field labels, attachment headers are set,
    optional version_id filtering isolates versions, and owner JWT auth is enforced.
    """
    owner_headers = _register_and_login(live_client, "export_owner")
    other_headers = _register_and_login(live_client, "export_other")

    ctx = _create_published_sample_form(live_client, owner_headers, "Export Verification Form")
    form_id = ctx["form_id"]
    v1_id = ctx["v1_id"]
    slug = ctx["slug"]
    f1 = ctx["fields_v1"]

    # Submit v1 response
    sub_v1 = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "completion_time_seconds": 45,
            "responses": [
                {"field_id": f1["Name"], "value": "Rahul"},
                {"field_id": f1["Email"], "value": "rahul@example.com"},
                {"field_id": f1["Experience"], "value": "Yes"},
            ],
        }
    )
    assert sub_v1.status_code == 201
    resp_v1_code = sub_v1.json()["response_id"]

    # Create v2 with an extra field and publish
    v2_draft = live_client.post(f"/api/v1/forms/{form_id}/new-draft", headers=owner_headers).json()
    v2_map = {f["label"]: f["id"] for f in v2_draft["fields"]}
    f_city = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "City", "field_type": "text", "is_required": False},
        headers=owner_headers
    ).json()["id"]
    pub_v2 = live_client.post(f"/api/v1/forms/{form_id}/publish", headers=owner_headers)
    assert pub_v2.status_code == 200
    v2_id = pub_v2.json()["version_id"]

    sub_v2 = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "completion_time_seconds": 60,
            "responses": [
                {"field_id": v2_map["Name"], "value": "Deepak"},
                {"field_id": v2_map["Email"], "value": "deepak@example.com"},
                {"field_id": v2_map["Experience"], "value": "No"},
                {"field_id": f_city, "value": "Bengaluru"},
            ],
        }
    )
    assert sub_v2.status_code == 201
    resp_v2_code = sub_v2.json()["response_id"]

    # Auth enforcement
    assert live_client.get(f"/api/v1/forms/{form_id}/export/csv").status_code == 401
    assert live_client.get(f"/api/v1/forms/{form_id}/export/json", headers=other_headers).status_code == 403

    # Full CSV export across all versions
    csv_res = live_client.get(f"/api/v1/forms/{form_id}/export/csv", headers=owner_headers)
    assert csv_res.status_code == 200
    assert 'attachment; filename="responses.csv"' in csv_res.headers.get("content-disposition", "")
    parsed_csv = list(csv.reader(io.StringIO(csv_res.text)))
    assert parsed_csv[0] == ["Response ID", "Submitted At", "Name", "Email", "Experience", "City"]
    assert len(parsed_csv) == 3
    exported_ids = {row[0] for row in parsed_csv[1:]}
    assert exported_ids == {resp_v1_code, resp_v2_code}

    # Version-filtered CSV export (v1 only)
    csv_v1 = live_client.get(
        f"/api/v1/forms/{form_id}/export/csv?version_id={v1_id}",
        headers=owner_headers
    )
    assert csv_v1.status_code == 200
    rows_v1 = list(csv.reader(io.StringIO(csv_v1.text)))
    assert rows_v1[0] == ["Response ID", "Submitted At", "Name", "Email", "Experience"]
    assert len(rows_v1) == 2
    assert rows_v1[1][0] == resp_v1_code
    assert rows_v1[1][2:] == ["Rahul", "rahul@example.com", "Yes"]

    # Full & version-filtered JSON export
    json_res = live_client.get(f"/api/v1/forms/{form_id}/export/json", headers=owner_headers)
    assert json_res.status_code == 200
    assert 'attachment; filename="responses.json"' in json_res.headers.get("content-disposition", "")
    json_data = json.loads(json_res.text)
    assert len(json_data) == 2
    assert {item["response_id"] for item in json_data} == {resp_v1_code, resp_v2_code}

    json_v2 = live_client.get(
        f"/api/v1/forms/{form_id}/export/json?version_id={v2_id}",
        headers=owner_headers
    )
    assert json_v2.status_code == 200
    v2_items = json.loads(json_v2.text)
    assert len(v2_items) == 1
    assert v2_items[0]["response_id"] == resp_v2_code
    assert v2_items[0]["Name"] == "Deepak"
    assert v2_items[0]["City"] == "Bengaluru"


def test_individual_response_detail_view(live_client: TestClient):
    """Verify GET /api/v1/responses/{id} returns full answers and enforces ownership."""
    owner_headers = _register_and_login(live_client, "detail_owner")
    other_headers = _register_and_login(live_client, "detail_other")

    ctx = _create_published_sample_form(live_client, owner_headers, "Response Detail Form")
    f = ctx["fields_v1"]

    sub_res = live_client.post(
        f"/api/v1/public/forms/{ctx['slug']}/submit",
        json={
            "completion_time_seconds": 75,
            "responses": [
                {"field_id": f["Name"], "value": "Ananya"},
                {"field_id": f["Email"], "value": "ananya@example.dev"},
                {"field_id": f["Experience"], "value": "Yes"},
            ],
        }
    )
    assert sub_res.status_code == 201
    sub_id = sub_res.json()["submission_id"]
    resp_code = sub_res.json()["response_id"]

    assert live_client.get(f"/api/v1/responses/{sub_id}").status_code == 401
    assert live_client.get(f"/api/v1/responses/{sub_id}", headers=other_headers).status_code == 403

    detail_res = live_client.get(f"/api/v1/responses/{sub_id}", headers=owner_headers)
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["submission_id"] == sub_id
    assert detail["response_id"] == resp_code
    assert detail["form_title"] == "Response Detail Form"
    assert detail["answers"]["Name"] == "Ananya"
    assert detail["answers"]["Email"] == "ananya@example.dev"
    assert detail["answers"]["Experience"] == "Yes"
    assert len(detail["responses"]) == 3


def test_bulk_delete_responses_and_audit_log(live_client: TestClient):
    """Verify bulk deletion removes selected submissions and records an AuditLog row in PostgreSQL."""
    owner_headers = _register_and_login(live_client, "del_owner")
    other_headers = _register_and_login(live_client, "del_other")

    ctx = _create_published_sample_form(live_client, owner_headers, "Bulk Delete Form")
    f = ctx["fields_v1"]
    form_id = ctx["form_id"]

    sub_ids = []
    for idx in range(3):
        r = live_client.post(
            f"/api/v1/public/forms/{ctx['slug']}/submit",
            json={
                "completion_time_seconds": 30 + idx,
                "responses": [
                    {"field_id": f["Name"], "value": f"Candidate {idx}"},
                    {"field_id": f["Email"], "value": f"cand{idx}@example.com"},
                    {"field_id": f["Experience"], "value": "Yes"},
                ],
            }
        )
        assert r.status_code == 201
        sub_ids.append(r.json()["submission_id"])

    # Unauthorized / cross-owner delete must be blocked
    forbidden_res = live_client.post(
        f"/api/v1/forms/{form_id}/responses/bulk-delete",
        json={"response_ids": sub_ids[:2]},
        headers=other_headers
    )
    assert forbidden_res.status_code == 403

    # Owner deletes first 2 responses via bulk-delete
    del_res = live_client.post(
        f"/api/v1/forms/{form_id}/responses/bulk-delete",
        json={"response_ids": sub_ids[:2]},
        headers=owner_headers
    )
    assert del_res.status_code == 200
    del_data = del_res.json()
    assert del_data["deleted_count"] == 2
    assert set(del_data["deleted_ids"]) == set(sub_ids[:2])
    audit_id = del_data["audit_log_id"]

    # Confirm deleted responses return 404 while 3rd response remains
    assert live_client.get(f"/api/v1/responses/{sub_ids[0]}", headers=owner_headers).status_code == 404
    assert live_client.get(f"/api/v1/responses/{sub_ids[2]}", headers=owner_headers).status_code == 200

    # Verify AuditLog record persisted in DB
    db = SessionLocal()
    try:
        log = db.get(AuditLog, uuid.UUID(audit_id))
        assert log is not None
        assert log.action == "BULK_DELETE_RESPONSES"
        assert str(log.form_id) == form_id
        assert set(log.target_ids) == set(sub_ids[:2])
    finally:
        db.close()

    # Delete remaining response via DELETE /responses endpoint
    del2_res = live_client.request(
        "DELETE",
        "/api/v1/responses",
        json={"response_ids": [sub_ids[2]]},
        headers=owner_headers
    )
    assert del2_res.status_code == 200
    assert del2_res.json()["deleted_count"] == 1


def test_retention_policy_update_and_auto_archive(live_client: TestClient):
    """Verify PATCH /retention saves retention_days and POST /retention/apply archives older responses with audit log."""
    owner_headers = _register_and_login(live_client, "ret_owner")
    ctx = _create_published_sample_form(live_client, owner_headers, "Retention Policy Form")
    f = ctx["fields_v1"]
    form_id = ctx["form_id"]

    # Submit 2 responses
    old_sub = live_client.post(
        f"/api/v1/public/forms/{ctx['slug']}/submit",
        json={
            "completion_time_seconds": 50,
            "responses": [
                {"field_id": f["Name"], "value": "Old Applicant"},
                {"field_id": f["Email"], "value": "old@example.com"},
                {"field_id": f["Experience"], "value": "Yes"},
            ],
        }
    ).json()["submission_id"]

    recent_sub = live_client.post(
        f"/api/v1/public/forms/{ctx['slug']}/submit",
        json={
            "completion_time_seconds": 55,
            "responses": [
                {"field_id": f["Name"], "value": "Recent Applicant"},
                {"field_id": f["Email"], "value": "recent@example.com"},
                {"field_id": f["Experience"], "value": "No"},
            ],
        }
    ).json()["submission_id"]

    # Backdate old_sub by 45 days in test database
    db = SessionLocal()
    try:
        old_dt = datetime.now(timezone.utc) - timedelta(days=45)
        sub_obj = db.get(Submission, uuid.UUID(old_sub))
        sub_obj.submitted_at = old_dt
        sub_obj.started_at = old_dt
        db.commit()
    finally:
        db.close()

    # Update retention policy to 30 days
    patch_res = live_client.patch(
        f"/api/v1/forms/{form_id}/retention",
        json={"retention_days": 30},
        headers=owner_headers
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["retention_days"] == 30

    # Apply retention archival
    apply_res = live_client.post(
        f"/api/v1/forms/{form_id}/retention/apply",
        json={},
        headers=owner_headers
    )
    assert apply_res.status_code == 200
    apply_data = apply_res.json()
    assert apply_data["archived_count"] == 1
    assert apply_data["archived_ids"] == [old_sub]
    assert apply_data["audit_log_id"] is not None

    # Active listing hides archived responses by default
    active_list = live_client.get(f"/api/v1/forms/{form_id}/responses", headers=owner_headers).json()
    assert active_list["retention_days"] == 30
    assert active_list["total"] == 1
    assert active_list["items"][0]["submission_id"] == recent_sub

    # Status=archived listing shows the archived response
    archived_list = live_client.get(
        f"/api/v1/forms/{form_id}/responses?status=archived",
        headers=owner_headers
    ).json()
    assert archived_list["total"] == 1
    assert archived_list["items"][0]["submission_id"] == old_sub
    assert archived_list["items"][0]["is_archived"] is True

    # Confirm AUTO_ARCHIVE_RETENTION audit log exists
    db = SessionLocal()
    try:
        log = db.get(AuditLog, uuid.UUID(apply_data["audit_log_id"]))
        assert log is not None
        assert log.action == "AUTO_ARCHIVE_RETENTION"
        assert log.target_ids == [old_sub]
    finally:
        db.close()
