"""
Milestone 2 Automated Test Suite.

Comprehensive verification for:
- Task 1: Conditional Rule Schema & Management APIs
- Task 2: Conditional Logic Evaluation Engine (All 5 operators, 3 actions, hidden field rejection, conditional required enforcement)
- Task 3: Server-Side Field Validation System (Text, Number, Email, Date, Dropdown, Rating, File Upload with structured 422 errors)
"""
import re
import io
import uuid
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.db.session import SessionLocal
from app.models.submission import Submission
from app.models.response_value import ResponseValue
from app.models.uploaded_file import UploadedFile
from app.models.form import Form


# ==============================================================================
# Rule Schema & Management APIs
# ==============================================================================
def test_conditional_rule_crud_and_validation(live_client: TestClient):
    """
    Test Rule CRUD endpoints and domain validation:
    - POST /forms/{id}/rules
    - GET /forms/{id}/rules
    - PUT /rules/{id}
    - DELETE /rules/{id}
    - Trigger cannot equal target (self-reference rejected)
    - Trigger and target must belong to same form version
    - Operator and action validation
    """
    # 1. Create a draft form with 3 fields
    res = live_client.post("/api/v1/forms", json={"title": "Conditional Rules Test Form"})
    assert res.status_code == 201
    form_id = res.json()["id"]

    f1 = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Has Experience?", "field_type": "dropdown", "options": [{"label": "Yes", "value": "yes"}, {"label": "No", "value": "no"}]}).json()
    f2 = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Years of Experience", "field_type": "number"}).json()
    f3 = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Portfolio URL", "field_type": "text"}).json()

    f1_id = f1["id"]
    f2_id = f2["id"]
    f3_id = f3["id"]

    # 2. Validation: Self-referencing rule rejected
    self_res = live_client.post(
        f"/api/v1/forms/{form_id}/rules",
        json={
            "name": "Invalid Self Rule",
            "trigger_field_id": f1_id,
            "operator": "equals",
            "comparison_value": "yes",
            "target_field_id": f1_id,
            "action": "show"
        }
    )
    assert self_res.status_code in (400, 422)

    # 3. Validation: Invalid operator rejected
    inv_op_res = live_client.post(
        f"/api/v1/forms/{form_id}/rules",
        json={
            "trigger_field_id": f1_id,
            "operator": "invalid_op",
            "comparison_value": "yes",
            "target_field_id": f2_id,
            "action": "show"
        }
    )
    assert inv_op_res.status_code in (400, 422)

    # 4. Validation: Invalid action rejected
    inv_act_res = live_client.post(
        f"/api/v1/forms/{form_id}/rules",
        json={
            "trigger_field_id": f1_id,
            "operator": "equals",
            "comparison_value": "yes",
            "target_field_id": f2_id,
            "action": "jump_to"
        }
    )
    assert inv_act_res.status_code in (400, 422)

    # 5. Validation: Field belonging to another form rejected
    foreign_form = live_client.post("/api/v1/forms", json={"title": "Other Form"}).json()
    foreign_field = live_client.post(f"/api/v1/forms/{foreign_form['id']}/fields", json={"label": "Other Field", "field_type": "text"}).json()

    cross_res = live_client.post(
        f"/api/v1/forms/{form_id}/rules",
        json={
            "trigger_field_id": f1_id,
            "operator": "equals",
            "comparison_value": "yes",
            "target_field_id": foreign_field["id"],
            "action": "show"
        }
    )
    assert cross_res.status_code == 400

    # 6. Valid Rule Creation: If Experience == "yes" -> Show Years of Experience
    create_rule_res = live_client.post(
        f"/api/v1/forms/{form_id}/rules",
        json={
            "name": "Show Years if Experienced",
            "trigger_field_id": f1_id,
            "operator": "equals",
            "comparison_value": "yes",
            "target_field_id": f2_id,
            "action": "show"
        }
    )
    assert create_rule_res.status_code == 201
    rule_data = create_rule_res.json()
    rule_id = rule_data["id"]
    assert rule_data["operator"] == "equals"
    assert rule_data["action"] == "show"
    assert rule_data["comparison_value"] == "yes"

    # 7. List Rules: GET /forms/{id}/rules
    list_res = live_client.get(f"/api/v1/forms/{form_id}/rules")
    assert list_res.status_code == 200
    rules = list_res.json()
    assert len(rules) == 1
    assert rules[0]["id"] == rule_id

    # 8. Update Rule: PUT /rules/{id}
    update_res = live_client.put(
        f"/api/v1/rules/{rule_id}",
        json={
            "name": "Require Years if Experienced",
            "action": "require"
        }
    )
    assert update_res.status_code == 200
    updated_rule = update_res.json()
    assert updated_rule["action"] == "require"
    assert updated_rule["name"] == "Require Years if Experienced"

    # 9. Delete Rule: DELETE /rules/{id}
    del_res = live_client.delete(f"/api/v1/rules/{rule_id}")
    assert del_res.status_code == 200
    assert "removed successfully" in del_res.json()["message"]

    # Verify rule no longer in list
    check_res = live_client.get(f"/api/v1/forms/{form_id}/rules")
    assert len(check_res.json()) == 0


# ==============================================================================
# Conditional Evaluation Engine (All 5 Operators, 3 Actions, Hidden Guard)
# ==============================================================================
def test_conditional_evaluation_all_operators_and_actions(live_client: TestClient):
    """
    Test conditional evaluation across all 5 operators:
    - equals
    - not_equals
    - contains
    - greater_than
    - is_empty
    And all 3 actions:
    - show
    - hide
    - require
    """
    # Create form with multiple trigger and target fields
    res = live_client.post("/api/v1/forms", json={"title": "Operators & Actions Test"})
    form_id = res.json()["id"]

    # Trigger fields
    f_role = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Role", "field_type": "text"}).json()
    f_score = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Score", "field_type": "number"}).json()
    f_skills = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Skills", "field_type": "multi_checkbox", "options": [{"label": "Python", "value": "python"}, {"label": "React", "value": "react"}]}).json()
    f_bio = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Bio", "field_type": "text"}).json()

    # Target fields
    f_manager = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Manager Name", "field_type": "text"}).json()
    f_scholarship = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Scholarship Details", "field_type": "text"}).json()
    f_github = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "GitHub Profile", "field_type": "text"}).json()
    f_prompt = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Prompt Question", "field_type": "text"}).json()

    # Rule 1 (equals -> show): If Role equals "lead" -> Show Manager Name
    live_client.post(f"/api/v1/forms/{form_id}/rules", json={"trigger_field_id": f_role["id"], "operator": "equals", "comparison_value": "lead", "target_field_id": f_manager["id"], "action": "show"})

    # Rule 2 (greater_than -> require): If Score greater_than 85 -> Require Scholarship Details
    live_client.post(f"/api/v1/forms/{form_id}/rules", json={"trigger_field_id": f_score["id"], "operator": "greater_than", "comparison_value": "85", "target_field_id": f_scholarship["id"], "action": "require"})

    # Rule 3 (contains -> show): If Skills contains "python" -> Show GitHub Profile
    live_client.post(f"/api/v1/forms/{form_id}/rules", json={"trigger_field_id": f_skills["id"], "operator": "contains", "comparison_value": "python", "target_field_id": f_github["id"], "action": "show"})

    # Rule 4 (is_empty -> show): If Bio is_empty -> Show Prompt Question
    live_client.post(f"/api/v1/forms/{form_id}/rules", json={"trigger_field_id": f_bio["id"], "operator": "is_empty", "comparison_value": None, "target_field_id": f_prompt["id"], "action": "show"})

    # Publish form and get link
    live_client.post(f"/api/v1/forms/{form_id}/publish")
    slug = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()["shareable_slug"]

    # Fetch public schema and confirm conditional_rules are included
    pub_schema = live_client.get(f"/api/v1/public/forms/{slug}").json()
    assert len(pub_schema["conditional_rules"]) == 4

    # Case A: When f_role is NOT "lead", f_manager is HIDDEN.
    # Submitting a value for hidden field f_manager must fail with HTTP 422!
    bad_sub = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "responses": [
                {"field_id": f_role["id"], "value": "developer"},
                {"field_id": f_manager["id"], "value": "Alice (Illegal Hidden Answer)"}
            ]
        }
    )
    assert bad_sub.status_code == 422
    err_json = bad_sub.json()
    assert "errors" in err_json
    assert f_manager["id"] in err_json["errors"]
    assert "hidden" in err_json["errors"][f_manager["id"]].lower()

    # Case B: When f_score > 85, f_scholarship is conditionally REQUIRED.
    # Submitting score=90 without scholarship details must fail with 422!
    cond_req_sub = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "responses": [
                {"field_id": f_role["id"], "value": "developer"},
                {"field_id": f_score["id"], "value": 95},
                {"field_id": f_bio["id"], "value": "Experienced developer"}  # bio not empty, so prompt is hidden
            ]
        }
    )
    assert cond_req_sub.status_code == 422
    assert f_scholarship["id"] in cond_req_sub.json()["errors"]
    assert "required" in cond_req_sub.json()["errors"][f_scholarship["id"]].lower()

    # Case C: Valid submission satisfying all conditional rules
    # Role = "lead" (manager shown and provided)
    # Score = 90 (scholarship provided)
    # Skills = ["python"] (github profile shown and provided)
    # Bio = "Hello" (prompt question hidden and not submitted)
    valid_sub = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "responses": [
                {"field_id": f_role["id"], "value": "lead"},
                {"field_id": f_manager["id"], "value": "Bob Manager"},
                {"field_id": f_score["id"], "value": 90},
                {"field_id": f_scholarship["id"], "value": "Merit Scholarship A"},
                {"field_id": f_skills["id"], "value": ["python"]},
                {"field_id": f_github["id"], "value": "https://github.com/developer"},
                {"field_id": f_bio["id"], "value": "Full stack engineer"}
            ]
        }
    )
    assert valid_sub.status_code == 201
    assert valid_sub.json()["status"] == "submitted"


def test_hide_action_and_not_equals_operator(live_client: TestClient):
    """
    Test 'not_equals' operator and 'hide' action:
    If Country not_equals "US" -> Hide SSN
    """
    res = live_client.post("/api/v1/forms", json={"title": "Hide & Not Equals Test"})
    form_id = res.json()["id"]

    f_country = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Country", "field_type": "text"}).json()
    f_ssn = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "SSN", "field_type": "text"}).json()

    # Rule: If Country not_equals "US" -> Hide SSN
    live_client.post(
        f"/api/v1/forms/{form_id}/rules",
        json={
            "trigger_field_id": f_country["id"],
            "operator": "not_equals",
            "comparison_value": "US",
            "target_field_id": f_ssn["id"],
            "action": "hide"
        }
    )

    live_client.post(f"/api/v1/forms/{form_id}/publish")
    slug = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()["shareable_slug"]

    # When Country is "IN", SSN is hidden. Submitting SSN must fail.
    sub_fail = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "responses": [
                {"field_id": f_country["id"], "value": "IN"},
                {"field_id": f_ssn["id"], "value": "123-45-6789"}
            ]
        }
    )
    assert sub_fail.status_code == 422
    assert f_ssn["id"] in sub_fail.json()["errors"]

    # When Country is "US", SSN is visible. Submitting SSN succeeds.
    sub_ok = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "responses": [
                {"field_id": f_country["id"], "value": "US"},
                {"field_id": f_ssn["id"], "value": "123-45-6789"}
            ]
        }
    )
    assert sub_ok.status_code == 201


# ==============================================================================
# Server-Side Field Validation System
# ==============================================================================
def test_server_side_validations_all_types(live_client: TestClient):
    """
    Test server-side validation for:
    - Text: min_length and max_length
    - Number: min_value and max_value
    - Email: format regex
    - Date: YYYY-MM-DD and min_date / max_date
    - Dropdown: option validity
    - Rating: integer and min_rating / max_rating
    - File Upload: allowed_extensions
    """
    res = live_client.post("/api/v1/forms", json={"title": "Validation Engine Test"})
    form_id = res.json()["id"]

    # 1. Text field with min_length=3, max_length=10
    f_text = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Nickname", "field_type": "text", "validation_config": {"min_length": 3, "max_length": 10}}
    ).json()

    # 2. Number field with min_value=18, max_value=65
    f_num = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Age", "field_type": "number", "validation_config": {"min_value": 18, "max_value": 65}}
    ).json()

    # 3. Email field
    f_email = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Work Email", "field_type": "email"}
    ).json()

    # 4. Date field with min_date=2026-01-01, max_date=2026-12-31
    f_date = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Event Date", "field_type": "date", "validation_config": {"min_date": "2026-01-01", "max_date": "2026-12-31"}}
    ).json()

    # 5. Dropdown with options: "engineer", "designer"
    f_drop = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Department", "field_type": "dropdown", "options": [{"label": "Engineering", "value": "engineer"}, {"label": "Design", "value": "designer"}]}
    ).json()

    # 6. Rating field with range 1 to 5
    f_rating = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Feedback Rating", "field_type": "rating", "validation_config": {"min_rating": 1, "max_rating": 5}}
    ).json()

    # 7. File upload with allowed_extensions: ["pdf", "docx"]
    f_file = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Resume", "field_type": "file_upload", "validation_config": {"allowed_extensions": ["pdf", "docx"]}}
    ).json()

    live_client.post(f"/api/v1/forms/{form_id}/publish")
    slug = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()["shareable_slug"]

    # Test A: Text too short (< 3 chars)
    sub_a = live_client.post(f"/api/v1/public/forms/{slug}/submit", json={"responses": [{"field_id": f_text["id"], "value": "Al"}]})
    assert sub_a.status_code == 422
    assert "at least 3" in sub_a.json()["errors"][f_text["id"]]

    # Test B: Text too long (> 10 chars)
    sub_b = live_client.post(f"/api/v1/public/forms/{slug}/submit", json={"responses": [{"field_id": f_text["id"], "value": "A_very_long_nickname_here"}]})
    assert sub_b.status_code == 422
    assert "not exceed 10" in sub_b.json()["errors"][f_text["id"]]

    # Test C: Number out of range (< 18 or > 65)
    sub_c = live_client.post(f"/api/v1/public/forms/{slug}/submit", json={"responses": [{"field_id": f_num["id"], "value": 15}]})
    assert sub_c.status_code == 422
    assert "at least 18" in sub_c.json()["errors"][f_num["id"]]

    sub_c2 = live_client.post(f"/api/v1/public/forms/{slug}/submit", json={"responses": [{"field_id": f_num["id"], "value": 75}]})
    assert sub_c2.status_code == 422
    assert "not exceed 65" in sub_c2.json()["errors"][f_num["id"]]

    # Test D: Email invalid format
    sub_d = live_client.post(f"/api/v1/public/forms/{slug}/submit", json={"responses": [{"field_id": f_email["id"], "value": "invalid-email-without-at"}]})
    assert sub_d.status_code == 422
    assert "Invalid email format" in sub_d.json()["errors"][f_email["id"]]

    # Test E: Date invalid format and range
    sub_e = live_client.post(f"/api/v1/public/forms/{slug}/submit", json={"responses": [{"field_id": f_date["id"], "value": "05/11/2026"}]})
    assert sub_e.status_code == 422
    assert "Invalid date format" in sub_e.json()["errors"][f_date["id"]]

    sub_e2 = live_client.post(f"/api/v1/public/forms/{slug}/submit", json={"responses": [{"field_id": f_date["id"], "value": "2025-12-31"}]})
    assert sub_e2.status_code == 422
    assert "on or after 2026-01-01" in sub_e2.json()["errors"][f_date["id"]]

    # Test F: Dropdown invalid choice
    sub_f = live_client.post(f"/api/v1/public/forms/{slug}/submit", json={"responses": [{"field_id": f_drop["id"], "value": "marketing"}]})
    assert sub_f.status_code == 422
    assert "invalid" in sub_f.json()["errors"][f_drop["id"]].lower()

    # Test G: Rating out of range (6 stars)
    sub_g = live_client.post(f"/api/v1/public/forms/{slug}/submit", json={"responses": [{"field_id": f_rating["id"], "value": 6}]})
    assert sub_g.status_code == 422
    assert "between 1 and 5" in sub_g.json()["errors"][f_rating["id"]]

    # Test H: File upload with forbidden extension (.exe)
    sub_h = live_client.post(f"/api/v1/public/forms/{slug}/submit", json={"responses": [{"field_id": f_file["id"], "value": "malware.exe"}]})
    assert sub_h.status_code == 422
    assert "not allowed" in sub_h.json()["errors"][f_file["id"]].lower()

    # Test I: All valid values submitted together -> Success 201
    valid_all = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "responses": [
                {"field_id": f_text["id"], "value": "Alex"},
                {"field_id": f_num["id"], "value": 25},
                {"field_id": f_email["id"], "value": "alex@company.com"},
                {"field_id": f_date["id"], "value": "2026-06-15"},
                {"field_id": f_drop["id"], "value": "engineer"},
                {"field_id": f_rating["id"], "value": 5},
                {"field_id": f_file["id"], "value": "alex_resume.pdf"}
            ]
        }
    )
    assert valid_all.status_code == 201
    sub_info = valid_all.json()
    assert sub_info["status"] == "submitted"

    # Verify records committed to PostgreSQL
    with SessionLocal() as db:
        sub_record = db.get(Submission, uuid.UUID(sub_info["submission_id"]))
        assert sub_record is not None
        stmt = select(ResponseValue).where(ResponseValue.submission_id == sub_record.id)
        saved_values = list(db.execute(stmt).scalars().all())
        assert len(saved_values) == 7


# ==============================================================================
# Submission Processing & Response Storage (RESP-XXXXXX, completion_time)
# ==============================================================================
def test_submission_processing_and_response_id(live_client: TestClient):
    """
    Test Task 4 submission processing:
    - Unique response ID generation: RESP-XXXXXX (e.g. RESP-A82K91)
    - Response contains 'Form submitted successfully' and 'response_id'
    - Real PostgreSQL persistence in submissions and response_values tables
    - completion_time_seconds persistence
    """
    res = live_client.post("/api/v1/forms", json={"title": "Job Application Submission Test"})
    assert res.status_code == 201
    form_id = res.json()["id"]

    f_name = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Applicant Name", "field_type": "text", "is_required": True}).json()
    f_email = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Email Address", "field_type": "email", "is_required": True}).json()

    # Publish form
    live_client.post(f"/api/v1/forms/{form_id}/publish")
    slug = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()["shareable_slug"]

    # Submit with tracked completion time (42 seconds)
    sub_res = live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "completion_time_seconds": 42,
            "responses": [
                {"field_id": f_name["id"], "value": "Rahul Sharma"},
                {"field_id": f_email["id"], "value": "rahul.sharma@example.com"}
            ]
        }
    )
    assert sub_res.status_code == 201
    data = sub_res.json()

    # Verify response format
    assert data["message"] == "Form submitted successfully"
    assert "response_id" in data
    assert re.match(r"^RESP-[A-Z0-9]{6}$", data["response_id"]), f"Response ID '{data['response_id']}' does not match RESP-XXXXXX pattern"
    assert data["status"] == "submitted"
    assert "submission_id" in data

    # Verify persistence in PostgreSQL
    with SessionLocal() as db:
        sub_uuid = uuid.UUID(data["submission_id"])
        sub_record = db.get(Submission, sub_uuid)
        assert sub_record is not None
        assert sub_record.response_id == data["response_id"]
        assert sub_record.completion_time_seconds == 42
        assert sub_record.status == "submitted"

        # Verify response_values
        vals = list(db.query(ResponseValue).filter(ResponseValue.submission_id == sub_uuid).all())
        assert len(vals) == 2
        val_texts = {v.field_id: v.value_text for v in vals}
        assert val_texts[uuid.UUID(f_name["id"])] == "Rahul Sharma"
        assert val_texts[uuid.UUID(f_email["id"])] == "rahul.sharma@example.com"


def test_admin_submissions_viewer_api(live_client: TestClient):
    """
    Test Admin Submissions API (GET /forms/{id}/submissions):
    - Retrieve all submissions for a form
    - Verification of total_submissions and average_completion_time_seconds
    - Response structure including answered labels, field types, and values
    """
    res = live_client.post("/api/v1/forms", json={"title": "Feedback Survey Form"})
    form_id = res.json()["id"]

    f_feed = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Comments", "field_type": "text"}).json()
    f_rate = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Rating", "field_type": "rating"}).json()

    live_client.post(f"/api/v1/forms/{form_id}/publish")
    slug = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()["shareable_slug"]

    # Submit 2 responses with different completion times
    live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "completion_time_seconds": 20,
            "responses": [
                {"field_id": f_feed["id"], "value": "Great experience!"},
                {"field_id": f_rate["id"], "value": 5}
            ]
        }
    )
    live_client.post(
        f"/api/v1/public/forms/{slug}/submit",
        json={
            "completion_time_seconds": 40,
            "responses": [
                {"field_id": f_feed["id"], "value": "Satisfactory."},
                {"field_id": f_rate["id"], "value": 4}
            ]
        }
    )

    # Fetch submissions via admin API
    subs_res = live_client.get(f"/api/v1/forms/{form_id}/submissions")
    assert subs_res.status_code == 200
    subs_data = subs_res.json()

    assert subs_data["form_id"] == form_id
    assert subs_data["total_submissions"] == 2
    assert subs_data["average_completion_time_seconds"] == 30.0  # (20 + 40) / 2
    assert len(subs_data["submissions"]) == 2

    # Check top submission details
    top_sub = subs_data["submissions"][0]
    assert "response_id" in top_sub
    assert top_sub["response_id"].startswith("RESP-")
    assert len(top_sub["responses"]) == 2
    assert any(r["label"] == "Comments" for r in top_sub["responses"])
    assert any(r["label"] == "Rating" for r in top_sub["responses"])


# ==============================================================================
# File Upload Management & Secure File Access
# ==============================================================================
def test_file_upload_validation_and_storage(live_client: TestClient):
    """
    Test Task 5 File Upload API (POST /upload):
    - Validate allowed types: pdf, doc, docx, jpg, png
    - Reject invalid types (e.g. .exe)
    - Validate max size 5 MB (reject oversized files)
    - Reject empty files (0 bytes)
    - Save with unique filename in uploads/ storage
    - Commit metadata to uploaded_files table
    """
    # 1. Valid PDF upload
    pdf_content = b"%PDF-1.4 sample resume content for testing purposes"
    pdf_file = io.BytesIO(pdf_content)

    res_pdf = live_client.post(
        "/api/v1/upload",
        files={"file": ("resume.pdf", pdf_file, "application/pdf")}
    )
    assert res_pdf.status_code == 201
    file_info = res_pdf.json()
    assert file_info["original_name"] == "resume.pdf"
    assert file_info["stored_name"].endswith("resume.pdf")
    assert file_info["file_size"] == len(pdf_content)
    assert file_info["file_path"].startswith("uploads/")
    assert "id" in file_info

    # Verify physical file existence in uploads/
    disk_file = Path(__file__).resolve().parent.parent / file_info["file_path"]
    assert disk_file.exists()
    assert disk_file.read_bytes() == pdf_content

    # Verify database persistence in uploaded_files
    with SessionLocal() as db:
        up_rec = db.get(UploadedFile, uuid.UUID(file_info["id"]))
        assert up_rec is not None
        assert up_rec.original_name == "resume.pdf"
        assert up_rec.stored_name == file_info["stored_name"]
        assert up_rec.file_size == len(pdf_content)

    # 2. Valid PNG image upload
    png_content = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRsample_image"
    res_png = live_client.post(
        "/api/v1/upload",
        files={"file": ("certificate.png", io.BytesIO(png_content), "image/png")}
    )
    assert res_png.status_code == 201
    assert res_png.json()["original_name"] == "certificate.png"

    # 3. Invalid file extension rejected (e.g. .exe)
    exe_content = b"MZ\x90\x00executable binary content"
    res_exe = live_client.post(
        "/api/v1/upload",
        files={"file": ("malicious.exe", io.BytesIO(exe_content), "application/x-msdownload")}
    )
    assert res_exe.status_code in (400, 422)
    assert "invalid file type" in res_exe.json()["detail"].lower()

    # 4. Oversized file rejected (> 5 MB)
    oversized_bytes = b"0" * (5 * 1024 * 1024 + 1024)  # 5 MB + 1 KB
    res_big = live_client.post(
        "/api/v1/upload",
        files={"file": ("giant_doc.pdf", io.BytesIO(oversized_bytes), "application/pdf")}
    )
    assert res_big.status_code == 400
    assert "5 mb" in res_big.json()["detail"].lower()

    # 5. Empty file rejected (0 bytes)
    res_empty = live_client.post(
        "/api/v1/upload",
        files={"file": ("empty.pdf", io.BytesIO(b""), "application/pdf")}
    )
    assert res_empty.status_code == 400
    assert "cannot be empty" in res_empty.json()["detail"].lower()


def test_secure_file_download_token_and_stream(live_client: TestClient):
    """
    Test Task 5 Secure Download Flow:
    - GET /files/{id}: Validates authorization, generates temporary 10-minute signed token
    - GET /download?token=...: Validates token and streams file payload
    - Expired/invalid tokens rejected with HTTP 403
    - Unauthorized access rejected
    """
    # Create form and upload an attachment
    form_res = live_client.post("/api/v1/forms", json={"title": "Document Verification Form"})
    form_id = form_res.json()["id"]

    file_content = b"%PDF-1.4 confidential certification document"
    upload_res = live_client.post(
        "/api/v1/upload",
        files={"file": ("certificate.pdf", io.BytesIO(file_content), "application/pdf")},
        data={"form_id": form_id}
    )
    assert upload_res.status_code == 201
    file_id = upload_res.json()["id"]

    # 1. Request temporary signed download token as authorized owner
    token_res = live_client.get(f"/api/v1/files/{file_id}")
    assert token_res.status_code == 200
    token_data = token_res.json()
    assert "token" in token_data
    assert "download_url" in token_data
    assert token_data["expires_in_seconds"] == 600
    token = token_data["token"]

    # 2. Download file using the signed token via GET /api/v1/download?token=...
    dl_res = live_client.get(f"/api/v1/download?token={token}")
    assert dl_res.status_code == 200
    assert dl_res.content == file_content
    assert "certificate.pdf" in dl_res.headers.get("content-disposition", "")

    # 3. Test root alias GET /download?token=...
    dl_root = live_client.get(f"/download?token={token}")
    assert dl_root.status_code == 200
    assert dl_root.content == file_content

    # 4. Invalid or tampered token rejected with HTTP 403
    bad_token_res = live_client.get("/api/v1/download?token=tampered_or_invalid_jwt_token")
    assert bad_token_res.status_code == 403
    assert "invalid or expired" in bad_token_res.json()["detail"].lower()

    # 5. Non-existent file ID rejected with 404
    missing_uuid = str(uuid.uuid4())
    missing_res = live_client.get(f"/api/v1/files/{missing_uuid}")
    assert missing_res.status_code == 404


def test_dropdown_value_and_label_matching_and_active_version_resolution(live_client: TestClient):
    """
    Test Milestone 2 Dropdown Value & Label Matching + Public Link Active Version Check:
    1. Dropdown option has label='Working Professional', value='working_professional'.
    2. Rule: When Category equals 'Working Professional' -> SHOW Previous Company.
    3. Respondent selects 'working_professional' -> Rule matches and SHOWs Previous Company.
    4. Publishing a new version (v2) ensures public link resolves active version (v2) and rules.
    """
    # Create form
    f_res = live_client.post("/api/v1/forms", json={"title": "Career Survey"})
    assert f_res.status_code == 201
    form_id = f_res.json()["id"]

    # 1. Dropdown field with distinct value and label
    cat_field = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Category",
            "field_type": "dropdown",
            "is_required": True,
            "options": [
                {"label": "Student", "value": "student"},
                {"label": "Working Professional", "value": "working_professional"}
            ]
        }
    ).json()

    # 2. Target field: Previous Company (text, is_required: True)
    comp_field = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Previous Company",
            "field_type": "text",
            "is_required": True
        }
    ).json()

    # 3. Add SHOW rule using the Label as comparison_value:
    # "When Category equals 'Working Professional' -> SHOW Previous Company"
    rule_res = live_client.post(
        f"/api/v1/forms/{form_id}/rules",
        json={
            "trigger_field_id": cat_field["id"],
            "operator": "equals",
            "comparison_value": "Working Professional",
            "target_field_id": comp_field["id"],
            "action": "show"
        }
    )
    assert rule_res.status_code == 201

    # Publish v1
    live_client.post(f"/api/v1/forms/{form_id}/publish")
    link_v1 = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()
    slug_v1 = link_v1["shareable_slug"]

    # Check public schema contains the conditional rule
    pub_v1 = live_client.get(f"/api/v1/public/forms/{slug_v1}").json()
    assert len(pub_v1["conditional_rules"]) == 1
    assert pub_v1["version_number"] == 1

    # Case A: Category = "student" -> Previous Company is HIDDEN
    # Submitting Previous Company must be rejected with 422
    fail_sub = live_client.post(
        f"/api/v1/public/forms/{slug_v1}/submit",
        json={
            "responses": [
                {"field_id": cat_field["id"], "value": "student"},
                {"field_id": comp_field["id"], "value": "Infosys (Illegal Hidden Field Answer)"}
            ]
        }
    )
    assert fail_sub.status_code == 422
    assert comp_field["id"] in fail_sub.json()["errors"]

    # Case B: Category = "working_professional" (option_value submitted)
    # Backend matches option_value to option_label -> Previous Company is SHOWN and required
    # Submitting with Previous Company succeeds
    ok_sub = live_client.post(
        f"/api/v1/public/forms/{slug_v1}/submit",
        json={
            "responses": [
                {"field_id": cat_field["id"], "value": "working_professional"},
                {"field_id": comp_field["id"], "value": "Infosys Limited"}
            ]
        }
    )
    assert ok_sub.status_code == 201
    assert ok_sub.json()["status"] == "submitted"
    assert "RESP-" in ok_sub.json()["response_id"]

    # Case C: Edit published form to create v2, and publish v2
    live_client.put(f"/api/v1/forms/{form_id}", json={"description": "Updated Survey v2"})
    live_client.post(f"/api/v1/forms/{form_id}/publish")
    link_v2 = live_client.post(f"/api/v1/forms/{form_id}/generate-link").json()
    slug_v2 = link_v2["shareable_slug"]

    # Verify that querying via the active slug_v2 resolves v2
    res_v2 = live_client.get(f"/api/v1/public/forms/{slug_v2}")
    assert res_v2.status_code == 200
    data_v2 = res_v2.json()
    assert data_v2["version_number"] == 2
    assert len(data_v2["conditional_rules"]) == 1

    # Verify that querying via the older slug_v1 also resolves the active published version (v2)
    res_v1_forward = live_client.get(f"/api/v1/public/forms/{slug_v1}")
    assert res_v1_forward.status_code == 200
    assert res_v1_forward.json()["version_number"] == 2
    assert len(res_v1_forward.json()["conditional_rules"]) == 1

