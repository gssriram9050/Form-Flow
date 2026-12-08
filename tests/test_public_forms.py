"""
Task 5 & Task 6 Integration Tests: Version Isolation, Shareable Links, and Public Submissions.

Validates against live local PostgreSQL:
- Editing published form creates a new draft version (version + 1) without mutating published snapshot
- Version snapshot retrieval (GET /forms/{id}/versions/{version_id})
- Shareable link generation (POST /forms/{id}/generate-link) with draft rejection
- Sanitized public schema retrieval (GET /public/forms/{slug}) with zero admin/owner metadata
- Availability status errors: 404 for invalid slug, 410 for archived form
- Live respondent response submission (POST /public/forms/{slug}/submit)
- Real PostgreSQL persistence for `submissions` and `response_values` tables
- Required question validation rejection (422)
"""
import uuid
from decimal import Decimal
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.db.session import SessionLocal
from app.models.submission import Submission
from app.models.response_value import ResponseValue


def test_edit_published_form_creates_new_draft_version(live_client: TestClient):
    """
    Test Task 5 Version Isolation:
    When a form is published, modifying its metadata or fields must NOT alter the
    published FormVersion snapshot. Instead, it must automatically create a new
    draft FormVersion (version_number + 1) and clone existing fields.
    """
    # 1. Create a draft form
    create_res = live_client.post(
        "/api/v1/forms",
        json={"title": f"Survey {uuid.uuid4().hex[:6]}", "description": "Version Test"}
    )
    assert create_res.status_code == 201
    form_id = create_res.json()["id"]

    # 2. Add Field 1 (Question A)
    f1_res = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Question A", "field_type": "text", "is_required": True}
    )
    assert f1_res.status_code == 201

    # 3. Publish Form (v1)
    pub_res = live_client.post(f"/api/v1/forms/{form_id}/publish")
    assert pub_res.status_code == 200
    pub_data = pub_res.json()
    assert pub_data["status"] == "published"
    assert pub_data["version_number"] == 1
    v1_id = pub_data["version_id"]

    # 4. Fetch Version 1 snapshot details
    v1_detail_res = live_client.get(f"/api/v1/forms/{form_id}/versions/{v1_id}")
    assert v1_detail_res.status_code == 200
    v1_detail = v1_detail_res.json()
    assert v1_detail["version_number"] == 1
    assert len(v1_detail["fields"]) == 1
    assert v1_detail["fields"][0]["label"] == "Question A"

    # 5. Add Field 2 to the published form -> must trigger ensure_draft_version (v2)
    f2_res = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Question B", "field_type": "number", "is_required": False}
    )
    assert f2_res.status_code == 201

    # 6. Check that form is now in draft status at version 2
    form_res = live_client.get(f"/api/v1/forms/{form_id}")
    assert form_res.status_code == 200
    form_data = form_res.json()
    assert form_data["status"] == "draft"
    assert form_data["version_number"] == 2
    assert len(form_data["fields"]) == 2

    # 7. CRITICAL VERIFICATION: Ensure v1 snapshot remains completely untouched (still 1 field)
    v1_check_res = live_client.get(f"/api/v1/forms/{form_id}/versions/{v1_id}")
    assert v1_check_res.status_code == 200
    v1_check = v1_check_res.json()
    assert v1_check["version_number"] == 1
    assert len(v1_check["fields"]) == 1
    assert v1_check["fields"][0]["label"] == "Question A"


def test_generate_shareable_link_and_draft_rejection(live_client: TestClient):
    """
    Test Task 6 Link Generation:
    - Attempting to generate a link on a draft form must fail with 400
    - Once published, generating link succeeds and returns URL-safe slug and URL
    - Subsequent calls return the same existing slug
    - Attempting to generate a link on an archived form fails with 400
    """
    # 1. Create a draft form
    res = live_client.post("/api/v1/forms", json={"title": "Draft Share Test"})
    form_id = res.json()["id"]

    # 2. Try to generate link on draft form -> must fail
    draft_link_res = live_client.post(f"/api/v1/forms/{form_id}/generate-link")
    assert draft_link_res.status_code == 400
    assert "Form must be published" in draft_link_res.json()["detail"]

    # 3. Publish form
    live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Full Name", "field_type": "text"}
    )
    pub_res = live_client.post(f"/api/v1/forms/{form_id}/publish")
    assert pub_res.status_code == 200

    # 4. Generate shareable link
    gen_res = live_client.post(f"/api/v1/forms/{form_id}/generate-link")
    assert gen_res.status_code == 200
    link_data = gen_res.json()
    slug = link_data["shareable_slug"]
    assert slug is not None
    assert len(slug) >= 6
    assert "/app?public=" in link_data["public_url"]
    assert link_data["version_number"] == 1

    # 5. Idempotency: second call returns same slug
    gen_res_2 = live_client.post(f"/api/v1/forms/{form_id}/generate-link")
    assert gen_res_2.status_code == 200
    assert gen_res_2.json()["shareable_slug"] == slug

    # 6. Archive form and verify link generation is rejected
    live_client.patch(f"/api/v1/forms/{form_id}/archive")
    arch_res = live_client.post(f"/api/v1/forms/{form_id}/generate-link")
    assert arch_res.status_code == 400
    assert "archived" in arch_res.json()["detail"]


def test_get_public_form_schema_sanitized(live_client: TestClient):
    """
    Test Task 6 Public Schema Sanitization:
    - Unauthenticated request to GET /public/forms/{slug} succeeds
    - Returns title, description, version_number, shareable_slug, fields, options
    - Absolutely ZERO admin metadata (owner_id, user emails, internal timestamps/flags) leaked
    """
    # Create and publish form with choice options
    res = live_client.post("/api/v1/forms", json={"title": "Public Feedback Form", "description": "Respondent View"})
    form_id = res.json()["id"]

    live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Satisfaction Level",
            "field_type": "dropdown",
            "is_required": True,
            "options": [
                {"label": "Satisfied", "value": "satisfied", "order_index": 0},
                {"label": "Neutral", "value": "neutral", "order_index": 1},
                {"label": "Unsatisfied", "value": "unsatisfied", "order_index": 2}
            ]
        }
    )
    live_client.post(f"/api/v1/forms/{form_id}/publish")
    link_data = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()
    slug = link_data["shareable_slug"]

    # Public unauthenticated request (no auth headers provided)
    pub_res = live_client.get(f"/api/v1/public/forms/{slug}")
    assert pub_res.status_code == 200
    data = pub_res.json()

    # Verify public contract
    assert data["title"] == "Public Feedback Form"
    assert data["description"] == "Respondent View"
    assert data["version_number"] == 1
    assert data["shareable_slug"] == slug
    assert len(data["fields"]) == 1
    field = data["fields"][0]
    assert field["label"] == "Satisfaction Level"
    assert field["field_type"] == "dropdown"
    assert field["is_required"] is True
    assert len(field["options"]) == 3
    assert field["options"][0]["label"] == "Satisfied"
    assert field["options"][0]["value"] == "satisfied"

    # Security check: Zero admin/owner leaks
    assert "owner_id" not in data
    assert "created_by" not in data
    assert "is_active" not in data
    assert "is_published" not in data
    assert "updated_at" not in data


def test_public_submission_persistence(live_client: TestClient):
    """
    Test Task 6 Live Public Submission:
    - Respondents submit answers via POST /public/forms/{slug}/submit
    - Answers are validated and committed to real PostgreSQL tables
    - Real `Submission` and `ResponseValue` rows are queryable in PostgreSQL
    """
    res = live_client.post("/api/v1/forms", json={"title": "Application Form"})
    form_id = res.json()["id"]

    # Question 1: Name (text, required)
    f1 = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Your Name", "field_type": "text", "is_required": True}
    ).json()

    # Question 2: Years of Experience (number, optional)
    f2 = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Years of Experience", "field_type": "number", "is_required": False}
    ).json()

    # Publish & get slug
    live_client.post(f"/api/v1/forms/{form_id}/publish")
    slug = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()["shareable_slug"]

    # Submit live respondent answer
    sub_payload = {
        "responses": [
            {"field_id": f1["id"], "value": "John Doe"},
            {"field_id": f2["id"], "value": 4.5}
        ],
        "completion_time_seconds": 38
    }

    sub_res = live_client.post(f"/api/v1/public/forms/{slug}/submit", json=sub_payload)
    assert sub_res.status_code == 201
    sub_data = sub_res.json()
    submission_id = sub_data["submission_id"]
    assert sub_data["status"] == "submitted"
    assert sub_data["submitted_at"] is not None

    # Verify real records in PostgreSQL database
    with SessionLocal() as db:
        sub_uuid = uuid.UUID(submission_id)
        db_sub = db.get(Submission, sub_uuid)
        assert db_sub is not None
        assert db_sub.status == "submitted"
        assert db_sub.completion_time_seconds == 38

        # Verify response values
        stmt = select(ResponseValue).where(ResponseValue.submission_id == sub_uuid)
        rv_list = list(db.execute(stmt).scalars().all())
        assert len(rv_list) == 2

        rv_map = {str(rv.field_id): rv for rv in rv_list}
        assert f1["id"] in rv_map
        assert rv_map[f1["id"]].value_text == "John Doe"

        assert f2["id"] in rv_map
        assert rv_map[f2["id"]].value_number == Decimal("4.5")


def test_public_submission_missing_required_field_rejected(live_client: TestClient):
    """
    Test that submitting without mandatory required questions returns 422 Unprocessable Entity.
    """
    res = live_client.post("/api/v1/forms", json={"title": "Mandatory Validation Test"})
    form_id = res.json()["id"]

    live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Mandatory Email", "field_type": "email", "is_required": True}
    )
    live_client.post(f"/api/v1/forms/{form_id}/publish")
    slug = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()["shareable_slug"]

    # Attempt submission with empty responses list
    sub_res = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={"responses": []}
    )
    assert sub_res.status_code == 422
    assert "Please provide answers for required questions" in sub_res.json()["detail"]


def test_public_form_archived_returns_410(live_client: TestClient):
    """
    Test that archived forms return HTTP 410 Gone for both retrieval and submissions.
    """
    res = live_client.post("/api/v1/forms", json={"title": "Archived Form Test"})
    form_id = res.json()["id"]
    live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Topic", "field_type": "text"}
    )
    live_client.post(f"/api/v1/forms/{form_id}/publish")
    slug = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()["shareable_slug"]

    # Archive the form
    live_client.patch(f"/api/v1/forms/{form_id}/archive")

    # Public fetch should return 410
    get_res = live_client.get(f"/api/v1/public/forms/{slug}")
    assert get_res.status_code == 410
    assert "archived" in get_res.json()["detail"]

    # Public submit should return 410
    sub_res = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={"responses": []}
    )
    assert sub_res.status_code == 410
    assert "archived" in sub_res.json()["detail"]


def test_public_form_invalid_slug_returns_404(live_client: TestClient):
    """
    Test that non-existent or invalid form slugs return HTTP 404 Not Found.
    """
    invalid_slug = f"invalid-slug-{uuid.uuid4().hex[:8]}"

    get_res = live_client.get(f"/api/v1/public/forms/{invalid_slug}")
    assert get_res.status_code == 404
    assert "Form not found" in get_res.json()["detail"]

    sub_res = live_client.post(
        f"/api/v1/public/forms/{invalid_slug}/submit",
        json={"responses": []}
    )
    assert sub_res.status_code == 404
    assert "Form not found" in sub_res.json()["detail"]


def test_get_version_detail_snapshot(live_client: TestClient):
    """
    Test Task 5.3: GET /forms/{id}/versions/{version_id} returns full read-only snapshot.
    """
    res = live_client.post("/api/v1/forms", json={"title": "Snapshot Test Form"})
    form_id = res.json()["id"]

    # Add 2 fields
    live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Full Name", "field_type": "text", "is_required": True}
    )
    live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Role",
            "field_type": "dropdown",
            "options": [{"label": "Developer", "value": "dev"}]
        }
    )

    # Publish
    pub_res = live_client.post(f"/api/v1/forms/{form_id}/publish")
    version_id = pub_res.json()["version_id"]

    # Retrieve snapshot by version_id
    detail_res = live_client.get(f"/api/v1/forms/{form_id}/versions/{version_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["version_number"] == 1
    assert detail["is_published"] is True
    assert len(detail["fields"]) == 2
    assert detail["fields"][0]["label"] == "Full Name"
    assert detail["fields"][1]["label"] == "Role"
    assert len(detail["fields"][1]["options"]) == 1
    assert detail["fields"][1]["options"][0]["value"] == "dev"

