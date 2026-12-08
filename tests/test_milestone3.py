"""
Milestone 3 Integration Tests:
- Task 1: Response Analytics & Metrics Dashboard (Start tracking, Completion Rate,
  Average Completion Time, Field-wise Distributions, Date Range & Version Filters)
- Task 2: Response Filtering, Search & Pagination (20/page pagination, Date Range,
  Field Value filter, Completion Status filter, Keyword Search)
"""
import io
import uuid
from datetime import datetime, timezone
from fastapi.testclient import TestClient

from app.db.session import SessionLocal
from app.models.submission import Submission


def _register_and_login(client: TestClient, suffix: str) -> dict:
    """Helper to register a fresh user and return Bearer auth headers."""
    email = f"m3_{suffix}_{uuid.uuid4().hex[:6]}@example.com"
    password = "StrongPassword123!"
    signup_res = client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": password, "full_name": f"M3 Owner {suffix}"}
    )
    assert signup_res.status_code == 201
    signin_res = client.post(
        "/api/v1/auth/signin",
        json={"email": email, "password": password}
    )
    assert signin_res.status_code == 200
    token = signin_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_start_tracking_and_completion_rate_analytics(live_client: TestClient):
    """
    Verify POST /public/forms/{slug}/start creates incomplete session,
    POST /submit upgrades it to submitted, and GET /forms/{id}/analytics
    computes (Completed / Started) * 100 and average completion time accurately.
    """
    headers = _register_and_login(live_client, "analytics")

    # Create and publish form with Dropdown + Rating + Text fields
    form_res = live_client.post(
        "/api/v1/forms",
        json={"title": "Job Application Analytics Test", "description": "Milestone 3 Task 1"},
        headers=headers
    )
    assert form_res.status_code == 201
    form_id = form_res.json()["id"]

    f_gender = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Gender",
            "field_type": "dropdown",
            "is_required": True,
            "options": [
                {"label": "Male", "value": "Male", "order_index": 0},
                {"label": "Female", "value": "Female", "order_index": 1},
                {"label": "Other", "value": "Other", "order_index": 2}
            ]
        },
        headers=headers
    ).json()

    f_rating = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Course Rating", "field_type": "rating", "is_required": True},
        headers=headers
    ).json()

    f_skills = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Skills",
            "field_type": "multi_checkbox",
            "options": [
                {"label": "Python", "value": "Python", "order_index": 0},
                {"label": "FastAPI", "value": "FastAPI", "order_index": 1}
            ]
        },
        headers=headers
    ).json()

    live_client.post(f"/api/v1/forms/{form_id}/publish", headers=headers)
    slug = live_client.post(f"/api/v1/forms/{form_id}/generate-link", headers=headers).json()["shareable_slug"]

    # Unauthorized & non-owner checks on analytics
    unauth_res = live_client.get(f"/api/v1/forms/{form_id}/analytics")
    assert unauth_res.status_code == 401

    other_headers = _register_and_login(live_client, "intruder")
    forbidden_res = live_client.get(f"/api/v1/forms/{form_id}/analytics", headers=other_headers)
    assert forbidden_res.status_code == 403

    # Initially zero responses
    empty_analytics = live_client.get(f"/api/v1/forms/{form_id}/analytics", headers=headers)
    assert empty_analytics.status_code == 200
    assert empty_analytics.json()["total_submissions"] == 0
    assert empty_analytics.json()["completion_rate"] == 0.0

    # Simulate 4 started sessions, 3 completed -> Completion rate = 75.0%
    # Sessions 1, 2, 3 complete with durations: 200s, 300s, 280s -> avg = 260s ("4m 20s")
    durations_and_answers = [
        (200, "Male", 5, ["Python", "FastAPI"]),
        (300, "Female", 4, ["Python"]),
        (280, "Male", 5, ["FastAPI"]),
    ]

    for dur, gender_val, rating_val, skills_val in durations_and_answers:
        start_res = live_client.post(f"/api/v1/public/forms/{slug}/start")
        assert start_res.status_code == 201
        session_id = start_res.json()["session_id"]
        assert start_res.json()["status"] == "incomplete"

        sub_res = live_client.post(
            f"/api/v1/public/forms/{slug}/submit",
            json={
                "session_id": session_id,
                "completion_time_seconds": dur,
                "responses": [
                    {"field_id": f_gender["id"], "value": gender_val},
                    {"field_id": f_rating["id"], "value": rating_val},
                    {"field_id": f_skills["id"], "value": skills_val}
                ]
            }
        )
        assert sub_res.status_code == 201
        assert sub_res.json()["submission_id"] == session_id
        assert sub_res.json()["status"] == "submitted"

    # Session 4 starts but does NOT submit (remains incomplete)
    abandoned_res = live_client.post(f"/api/v1/public/forms/{slug}/start")
    assert abandoned_res.status_code == 201

    # Fetch analytics
    an_res = live_client.get(f"/api/v1/forms/{form_id}/analytics", headers=headers)
    assert an_res.status_code == 200
    data = an_res.json()

    assert data["total_submissions"] == 3
    assert data["started_submissions"] == 4
    assert data["incomplete_submissions"] == 1
    assert data["completion_rate"] == 75.0  # (3 / 4) * 100
    assert data["average_completion_time_seconds"] == 260.0
    assert data["average_completion_time"] == "4m 20s"

    # Verify Dropdown & Rating distributions
    dists = {d["label"]: d for d in data["field_distributions"]}
    assert "Gender" in dists
    gender_bd = {b["label"]: b for b in dists["Gender"]["breakdown"]}
    assert gender_bd["Male"]["count"] == 2
    assert gender_bd["Male"]["percentage"] == 66.7
    assert gender_bd["Female"]["count"] == 1
    assert gender_bd["Female"]["percentage"] == 33.3
    assert gender_bd["Other"]["count"] == 0

    assert "Course Rating" in dists
    rating_bd = {b["value"]: b for b in dists["Course Rating"]["breakdown"]}
    assert len(dists["Course Rating"]["breakdown"]) == 5  # Full 1-5 star buckets
    assert rating_bd["5"]["count"] == 2
    assert rating_bd["4"]["count"] == 1
    assert rating_bd["3"]["count"] == 0

    assert "Skills" in dists
    skills_bd = {b["label"]: b for b in dists["Skills"]["breakdown"]}
    assert skills_bd["Python"]["count"] == 2
    assert skills_bd["FastAPI"]["count"] == 2


def test_analytics_version_and_date_range_filtering(live_client: TestClient):
    """
    Verify GET /forms/{id}/analytics accurately filters by `version_id` and `from_date`/`to_date`.
    """
    headers = _register_and_login(live_client, "verfilter")
    form_id = live_client.post(
        "/api/v1/forms",
        json={"title": "Versioned Survey"},
        headers=headers
    ).json()["id"]

    f_dept_v1 = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Department",
            "field_type": "dropdown",
            "options": [
                {"label": "IT", "value": "IT", "order_index": 0},
                {"label": "HR", "value": "HR", "order_index": 1}
            ]
        },
        headers=headers
    ).json()

    v1_detail = live_client.post(f"/api/v1/forms/{form_id}/publish", headers=headers).json()
    v1_id = v1_detail["version_id"]
    slug_v1 = v1_detail["shareable_slug"]

    # Submit 1 response on v1 (Department = IT)
    sub_v1 = live_client.post(
        f"/api/v1/public/forms/{slug_v1}/submit",
        json={"completion_time_seconds": 60, "responses": [{"field_id": f_dept_v1["id"], "value": "IT"}]}
    ).json()

    # Backdate v1 submission to 2026-01-15 for date range test
    with SessionLocal() as db:
        s1 = db.get(Submission, uuid.UUID(sub_v1["submission_id"]))
        s1.submitted_at = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
        s1.started_at = datetime(2026, 1, 15, 11, 59, tzinfo=timezone.utc)
        db.commit()

    # Create & publish v2
    v2_draft = live_client.post(f"/api/v1/forms/{form_id}/new-draft", headers=headers).json()
    v2_dept_id = v2_draft["fields"][0]["id"]
    v2_pub = live_client.post(f"/api/v1/forms/{form_id}/publish", headers=headers).json()
    v2_id = v2_pub["version_id"]
    slug_v2 = v2_pub["shareable_slug"]

    # Submit 1 response on v2 (Department = HR) in Feb 2026
    sub_v2 = live_client.post(
        f"/api/v1/public/forms/{slug_v2}/submit",
        json={"completion_time_seconds": 120, "responses": [{"field_id": v2_dept_id, "value": "HR"}]}
    ).json()
    with SessionLocal() as db:
        s2 = db.get(Submission, uuid.UUID(sub_v2["submission_id"]))
        s2.submitted_at = datetime(2026, 2, 10, 12, 0, tzinfo=timezone.utc)
        s2.started_at = datetime(2026, 2, 10, 11, 58, tzinfo=timezone.utc)
        db.commit()

    # All versions -> 2 submissions
    all_an = live_client.get(f"/api/v1/forms/{form_id}/analytics", headers=headers).json()
    assert all_an["total_submissions"] == 2
    assert all_an["average_completion_time_seconds"] == 90.0

    # Filter by v1 only -> 1 submission (IT)
    v1_an = live_client.get(f"/api/v1/forms/{form_id}/analytics?version_id={v1_id}", headers=headers).json()
    assert v1_an["total_submissions"] == 1
    assert v1_an["average_completion_time_seconds"] == 60.0
    v1_bd = {b["label"]: b["count"] for b in v1_an["field_distributions"][0]["breakdown"]}
    assert v1_bd["IT"] == 1
    assert v1_bd["HR"] == 0

    # Filter by v2 only -> 1 submission (HR)
    v2_an = live_client.get(f"/api/v1/forms/{form_id}/analytics?version_id={v2_id}", headers=headers).json()
    assert v2_an["total_submissions"] == 1
    assert v2_an["average_completion_time_seconds"] == 120.0

    # Filter by January 2026 date range -> 1 submission
    jan_an = live_client.get(
        f"/api/v1/forms/{form_id}/analytics?from_date=2026-01-01&to_date=2026-01-31",
        headers=headers
    ).json()
    assert jan_an["total_submissions"] == 1
    assert jan_an["average_completion_time_seconds"] == 60.0


def test_paginated_responses_filtering_and_search(live_client: TestClient):
    """
    Verify Milestone 3 Task 2 (GET /forms/{id}/responses):
    - Pagination with page_size=20 across 25 submissions (page 1 -> 20, page 2 -> 5)
    - Status filtering: completed vs incomplete
    - Date range filtering: from_date & to_date
    - Field filtering: field_id + field_value (exact choice guard: Male != Female)
    - Keyword search across response_id (RESP-XXXXXX) and answer text
    - Uploaded file metadata preserved inside paginated items
    """
    headers = _register_and_login(live_client, "respfilter")
    form_id = live_client.post(
        "/api/v1/forms",
        json={"title": "Candidate Screening Pipeline"},
        headers=headers
    ).json()["id"]

    f_name = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Candidate Name", "field_type": "text", "is_required": True},
        headers=headers
    ).json()
    f_exp = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Experience",
            "field_type": "dropdown",
            "options": [
                {"label": "Yes", "value": "Yes", "order_index": 0},
                {"label": "No", "value": "No", "order_index": 1}
            ]
        },
        headers=headers
    ).json()
    f_gender = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Gender",
            "field_type": "dropdown",
            "options": [
                {"label": "Male", "value": "Male", "order_index": 0},
                {"label": "Female", "value": "Female", "order_index": 1}
            ]
        },
        headers=headers
    ).json()
    f_resume = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Resume", "field_type": "file_upload"},
        headers=headers
    ).json()

    live_client.post(f"/api/v1/forms/{form_id}/publish", headers=headers)
    slug = live_client.post(f"/api/v1/forms/{form_id}/generate-link", headers=headers).json()["shareable_slug"]

    # Upload a sample PDF resume for the first candidate
    up_res = live_client.post(
        "/api/v1/upload",
        files={"file": ("candidate_cv.pdf", io.BytesIO(b"%PDF-1.4 sample cv"), "application/pdf")},
        data={"form_id": form_id}
    )
    assert up_res.status_code == 201
    uploaded_path = up_res.json()["file_path"]

    # Create 22 completed submissions + 3 incomplete started sessions = 25 total records
    special_resp_id = None
    for i in range(22):
        is_exp = "Yes" if i < 10 else "No"
        gender = "Male" if i % 2 == 0 else "Female"
        name = "Alice SpecialCandidate" if i == 0 else f"Candidate {i:02d}"
        responses_payload = [
            {"field_id": f_name["id"], "value": name},
            {"field_id": f_exp["id"], "value": is_exp},
            {"field_id": f_gender["id"], "value": gender},
        ]
        if i == 0:
            responses_payload.append({"field_id": f_resume["id"], "value": uploaded_path})

        sub = live_client.post(
            f"/api/v1/public/forms/{slug}/submit",
            json={"completion_time_seconds": 30 + i, "responses": responses_payload}
        )
        assert sub.status_code == 201
        if i == 0:
            special_resp_id = sub.json()["response_id"]
            # Backdate submission 0 to Jan 2026 for date filtering test
            with SessionLocal() as db:
                s_obj = db.get(Submission, uuid.UUID(sub.json()["submission_id"]))
                s_obj.submitted_at = datetime(2026, 1, 20, 10, 0, tzinfo=timezone.utc)
                s_obj.started_at = datetime(2026, 1, 20, 9, 59, tzinfo=timezone.utc)
                db.commit()

    for _ in range(3):
        st = live_client.post(f"/api/v1/public/forms/{slug}/start")
        assert st.status_code == 201

    # 1. Default pagination (page=1, page_size=20)
    p1 = live_client.get(f"/api/v1/forms/{form_id}/responses", headers=headers)
    assert p1.status_code == 200
    d1 = p1.json()
    assert d1["total"] == 25
    assert d1["page"] == 1
    assert d1["page_size"] == 20
    assert d1["total_pages"] == 2
    assert len(d1["items"]) == 20

    # Page 2 -> remaining 5 items
    p2 = live_client.get(f"/api/v1/forms/{form_id}/responses?page=2&page_size=20", headers=headers)
    assert p2.status_code == 200
    d2 = p2.json()
    assert len(d2["items"]) == 5

    # 2. Completion status filter
    comp = live_client.get(f"/api/v1/forms/{form_id}/responses?status=completed", headers=headers).json()
    assert comp["total"] == 22

    incomp = live_client.get(f"/api/v1/forms/{form_id}/responses?status=incomplete", headers=headers).json()
    assert incomp["total"] == 3
    assert all(item["status"] == "incomplete" for item in incomp["items"])

    # 3. Field value filter: Experience = Yes (10 records)
    exp_yes = live_client.get(
        f"/api/v1/forms/{form_id}/responses?field_id={f_exp['id']}&field_value=Yes",
        headers=headers
    ).json()
    assert exp_yes["total"] == 10

    # Exact choice verification: Gender = Male should NOT return Female (11 records, not 22)
    male_only = live_client.get(
        f"/api/v1/forms/{form_id}/responses?field_id={f_gender['id']}&field_value=Male",
        headers=headers
    ).json()
    assert male_only["total"] == 11
    for item in male_only["items"]:
        assert item["answers"]["Gender"] == "Male"

    # 4. Date range filter (Jan 2026 -> 1 record: Alice SpecialCandidate)
    jan_only = live_client.get(
        f"/api/v1/forms/{form_id}/responses?from_date=2026-01-01&to_date=2026-01-31",
        headers=headers
    ).json()
    assert jan_only["total"] == 1
    assert jan_only["items"][0]["response_id"] == special_resp_id
    # Verify uploaded file metadata on that response
    resume_ans = next(r for r in jan_only["items"][0]["responses"] if r["label"] == "Resume")
    assert resume_ans["file_name"] == "candidate_cv.pdf"
    assert resume_ans["file_id"] is not None

    # 5. Keyword search by response_id and answer text
    by_code = live_client.get(
        f"/api/v1/forms/{form_id}/responses?search={special_resp_id}",
        headers=headers
    ).json()
    assert by_code["total"] == 1
    assert by_code["items"][0]["response_id"] == special_resp_id

    by_text = live_client.get(
        f"/api/v1/forms/{form_id}/responses?search=SpecialCandidate",
        headers=headers
    ).json()
    assert by_text["total"] == 1
    assert by_text["items"][0]["answers"]["Candidate Name"] == "Alice SpecialCandidate"
