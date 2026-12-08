"""
Form Management and Versioning Integration Tests.

Validates all Task 4 and Task 5 endpoints against live PostgreSQL:
- POST /forms
- GET /forms/{id}
- PUT /forms/{id}
- PATCH /forms/{id}/archive
- POST /forms/{id}/fields (with options & JSONB validation)
- DELETE /fields/{id}
- PATCH /forms/{id}/reorder-fields
- POST /forms/{id}/publish
- GET /forms/{id}/versions
"""
import uuid
from fastapi.testclient import TestClient


def test_create_and_get_form(live_client: TestClient):
    """Test creating a draft form and retrieving its complete schema."""
    form_title = f"Internship Survey {uuid.uuid4().hex[:6]}"
    res = live_client.post(
        "/api/v1/forms",
        json={"title": form_title, "description": "Infosys Springboard Feedback"}
    )
    assert res.status_code == 201
    form_data = res.json()
    assert form_data["title"] == form_title
    assert form_data["status"] == "draft"
    form_id = form_data["id"]

    # Fetch form schema
    get_res = live_client.get(f"/api/v1/forms/{form_id}")
    assert get_res.status_code == 200
    schema = get_res.json()
    assert schema["id"] == form_id
    assert schema["title"] == form_title
    assert schema["version_number"] == 1
    assert isinstance(schema["fields"], list)
    assert len(schema["fields"]) == 0


def test_update_form_draft_allowed_and_archived_rejected(live_client: TestClient):
    """Test PUT /forms/{id} is allowed for draft, and rejected once archived."""
    res = live_client.post(
        "/api/v1/forms",
        json={"title": "Draft Form", "description": "Original text"}
    )
    form_id = res.json()["id"]

    # Update while in draft
    put_res = live_client.put(
        f"/api/v1/forms/{form_id}",
        json={"title": "Updated Draft Title", "description": "Modified text"}
    )
    assert put_res.status_code == 200
    assert put_res.json()["title"] == "Updated Draft Title"

    # Archive the form
    arch_res = live_client.patch(f"/api/v1/forms/{form_id}/archive")
    assert arch_res.status_code == 200
    assert arch_res.json()["status"] == "archived"

    # Attempting to update an archived form must fail with 400
    fail_res = live_client.put(
        f"/api/v1/forms/{form_id}",
        json={"title": "Should Fail"}
    )
    assert fail_res.status_code == 400
    assert "Only 'draft' forms can be modified" in fail_res.json()["detail"]


def test_add_fields_with_jsonb_validation_and_options(live_client: TestClient):
    """Test adding fields with validation_config and options."""
    res = live_client.post(
        "/api/v1/forms",
        json={"title": "Job Application", "description": "Software Engineer"}
    )
    form_id = res.json()["id"]

    # Field 1: Text Field (Full Name)
    f1_res = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Full Name",
            "field_type": "text",
            "placeholder": "Enter your full legal name",
            "is_required": True,
            "validation_config": {"min_length": 3, "max_length": 100}
        }
    )
    assert f1_res.status_code == 201
    f1 = f1_res.json()
    assert f1["label"] == "Full Name"
    assert f1["field_type"] == "text"
    assert f1["display_order"] == 0
    assert f1["validation_config"]["min_length"] == 3

    # Field 2: Dropdown Field with Options (Experience Level)
    f2_res = live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={
            "label": "Experience Level",
            "field_type": "dropdown",
            "is_required": True,
            "options": [
                {"label": "Entry Level (0-1 yrs)", "value": "entry"},
                {"label": "Mid Level (2-5 yrs)", "value": "mid"},
                {"label": "Senior Level (5+ yrs)", "value": "senior"}
            ]
        }
    )
    assert f2_res.status_code == 201
    f2 = f2_res.json()
    assert f2["field_type"] == "dropdown"
    assert f2["display_order"] == 1
    assert len(f2["options"]) == 3
    assert f2["options"][0]["label"] == "Entry Level (0-1 yrs)"


def test_delete_field_and_reorder_fields(live_client: TestClient):
    """Test deleting fields and reordering remaining sequence."""
    res = live_client.post(
        "/api/v1/forms",
        json={"title": "Reorder Test Form"}
    )
    form_id = res.json()["id"]

    # Add 3 fields: A, B, C
    f_a = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Field A", "field_type": "text"}).json()
    f_b = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Field B", "field_type": "text"}).json()
    f_c = live_client.post(f"/api/v1/forms/{form_id}/fields", json={"label": "Field C", "field_type": "text"}).json()

    # Reorder: B, A, C
    reorder_res = live_client.patch(
        f"/api/v1/forms/{form_id}/reorder-fields",
        json={"field_ids": [f_b["id"], f_a["id"], f_c["id"]]}
    )
    assert reorder_res.status_code == 200
    fields = reorder_res.json()["fields"]
    assert fields[0]["label"] == "Field B"
    assert fields[0]["display_order"] == 0
    assert fields[1]["label"] == "Field A"
    assert fields[1]["display_order"] == 1
    assert fields[2]["label"] == "Field C"
    assert fields[2]["display_order"] == 2

    # Delete Field A
    del_res = live_client.delete(f"/api/v1/fields/{f_a['id']}")
    assert del_res.status_code == 200

    # Verify Field A is gone and sequence recompacted
    updated_schema = live_client.get(f"/api/v1/forms/{form_id}").json()
    assert len(updated_schema["fields"]) == 2
    labels = [f["label"] for f in updated_schema["fields"]]
    assert "Field A" not in labels
    assert labels == ["Field B", "Field C"]


def test_publish_form_and_version_history(live_client: TestClient):
    """Test Task 5 publishing workflow and version history retrieval."""
    res = live_client.post(
        "/api/v1/forms",
        json={"title": "Publishable Form", "description": "v1 ready"}
    )
    form_id = res.json()["id"]

    # Add a field
    live_client.post(
        f"/api/v1/forms/{form_id}/fields",
        json={"label": "Full Name", "field_type": "text", "is_required": True}
    )

    # Publish form
    pub_res = live_client.post(f"/api/v1/forms/{form_id}/publish")
    assert pub_res.status_code == 200
    pub_data = pub_res.json()
    assert pub_data["status"] == "published"
    assert pub_data["version_number"] == 1

    # Check version history
    versions_res = live_client.get(f"/api/v1/forms/{form_id}/versions")
    assert versions_res.status_code == 200
    versions = versions_res.json()
    assert len(versions) >= 1
    v1 = versions[0]
    assert v1["version_number"] == 1
    assert v1["is_active"] is True
    assert v1["is_published"] is True
    assert v1["published_at"] is not None
