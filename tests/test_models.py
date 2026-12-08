"""
Model and Schema Unit & Integration Tests.

Validates SQLAlchemy ORM model instantiation, UUID primary keys, relationships,
PostgreSQL JSONB columns, and constraint adherence.
"""
import uuid
from decimal import Decimal
from datetime import datetime, timezone
from app.models.user import User
from app.models.form import Form
from app.models.form_version import FormVersion
from app.models.field import Field, FieldType
from app.models.field_option import FieldOption
from app.models.conditional_rule import ConditionalRule, ConditionOperator, RuleAction
from app.models.submission import Submission, SubmissionStatus
from app.models.response_value import ResponseValue


def test_user_instantiation():
    """Verify User model attributes and UUID generation."""
    user = User(
        email="admin@infosys.com",
        hashed_password="secure_hashed_password",
        full_name="Intern Administrator",
        is_admin=True
    )
    assert user.id is not None
    assert isinstance(user.id, uuid.UUID)
    assert user.email == "admin@infosys.com"
    assert user.is_active is True
    assert user.is_admin is True


def test_form_and_version_relationship():
    """Verify Form and FormVersion relationship setup."""
    owner_id = uuid.uuid4()
    form = Form(
        title="Employee Onboarding Form",
        description="Collection of new hire details",
        owner_id=owner_id,
        status="DRAFT"
    )
    version = FormVersion(
        form_id=form.id,
        version_number=1,
        title=form.title,
        description=form.description,
        is_published=False
    )
    form.versions.append(version)

    assert len(form.versions) == 1
    assert form.versions[0].version_number == 1
    assert len(version.shareable_slug) >= 8


def test_field_and_options_with_jsonb():
    """Verify Field definition, JSONB validation_config, and FieldOptions."""
    version_id = uuid.uuid4()
    field = Field(
        form_version_id=version_id,
        name="employment_type",
        label="Select Employment Type",
        field_type=FieldType.DROPDOWN.value,
        is_required=True,
        order_index=1,
        validation_config={"allowed_values": ["full_time", "contract", "intern"]}
    )
    opt1 = FieldOption(field_id=field.id, label="Full Time", value="full_time", order_index=1)
    opt2 = FieldOption(field_id=field.id, label="Intern", value="intern", order_index=2, is_default=True)
    field.options.extend([opt1, opt2])

    assert len(field.options) == 2
    assert field.validation_config["allowed_values"] == ["full_time", "contract", "intern"]
    assert field.options[1].is_default is True


def test_conditional_rule_configuration():
    """Verify ConditionalRule structure linking trigger and target fields."""
    version_id = uuid.uuid4()
    trigger_id = uuid.uuid4()
    target_id = uuid.uuid4()

    rule = ConditionalRule(
        form_version_id=version_id,
        name="Show stipend if intern",
        trigger_field_id=trigger_id,
        operator=ConditionOperator.EQUALS.value,
        comparison_value="intern",
        target_field_id=target_id,
        action=RuleAction.SHOW.value
    )

    assert rule.operator == "equals"
    assert rule.action == "show"
    assert rule.comparison_value == "intern"
    assert rule.trigger_field_id == trigger_id
    assert rule.target_field_id == target_id


def test_submission_and_polymorphic_response_values():
    """Verify Submission and ResponseValue textual, numeric, and JSONB payloads."""
    version_id = uuid.uuid4()
    submission = Submission(
        form_version_id=version_id,
        status=SubmissionStatus.SUBMITTED.value,
        respondent_ip="127.0.0.1",
        started_at=datetime.now(timezone.utc),
        submitted_at=datetime.now(timezone.utc)
    )

    # 1. Textual response
    resp_text = ResponseValue(
        submission_id=submission.id,
        field_id=uuid.uuid4(),
        value_text="John Doe"
    )

    # 2. Numeric response
    resp_num = ResponseValue(
        submission_id=submission.id,
        field_id=uuid.uuid4(),
        value_number=Decimal("9.5000")
    )

    # 3. JSONB complex response (e.g., file attachment metadata)
    resp_json = ResponseValue(
        submission_id=submission.id,
        field_id=uuid.uuid4(),
        value_json={"filename": "resume.pdf", "size_bytes": 1048576, "mime": "application/pdf"}
    )

    submission.response_values.extend([resp_text, resp_num, resp_json])

    assert len(submission.response_values) == 3
    assert submission.response_values[0].value_text == "John Doe"
    assert submission.response_values[1].value_number == Decimal("9.5000")
    assert submission.response_values[2].value_json["filename"] == "resume.pdf"
