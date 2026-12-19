"""
Form Management Service (Async Neon PostgreSQL Adapter).

Implements form creation, editing, dynamic field & validation config persistence,
conditional logic rules, version publishing/snapshots, public submissions,
and admin submission viewing using parameterized PostgreSQL queries.
"""
import json
import re
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.db.postgres import (
    PostgresDatabase,
    field_from_row,
    form_from_row,
    option_from_row,
    parse_dt,
    parse_json,
    parse_uuid,
    rule_from_row,
    string_array_param,
    submission_from_row,
    to_bool,
    uploaded_file_from_row,
    utcnow,
    version_from_row,
)
from app.schemas.conditional_rule import ConditionalRuleCreate, ConditionalRuleUpdate
from app.schemas.field import FieldCreate, FieldReorderRequest, FieldUpdate
from app.schemas.form import (
    FormCreate,
    FormDetailResponse,
    FormResponse,
    FormSubmissionsListResponse,
    FormUpdate,
    FormVersionDetailResponse,
    FormVersionSummary,
    GenerateLinkResponse,
    PublicField,
    PublicFieldOption,
    PublicFormResponse,
    PublicRule,
    PublicStartResponse,
    PublicSubmissionCreate,
    PublicSubmissionResponse,
    SubmissionDetailItem,
    SubmissionFieldResponseItem,
)
from app.services.conditional_engine import compute_form_state
from app.services.field_validator import validate_field_value


def _generate_safe_name(label: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", label.strip().lower()).strip("_")
    return slug[:90] if slug else "field"


def _ensure_unique_field_name(base_name: str, existing_names: set[str]) -> str:
    candidate = base_name
    counter = 2
    while candidate in existing_names:
        suffix = f"_{counter}"
        candidate = f"{base_name[:90 - len(suffix)]}{suffix}"
        counter += 1
    existing_names.add(candidate)
    return candidate


async def _generate_unique_slug(db: PostgresDatabase, title: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.strip().lower()).strip("-")[:40] or "form"
    for _ in range(10):
        candidate = f"{base}-{uuid.uuid4().hex[:6]}"
        existing = await db.fetch_one(
            "SELECT id FROM form_versions WHERE shareable_slug = ?",
            candidate,
        )
        if not existing:
            return candidate
    return f"form-{uuid.uuid4().hex[:10]}"


async def _generate_unique_response_id(db: PostgresDatabase) -> str:
    for _ in range(10):
        candidate = f"RESP-{uuid.uuid4().hex[:6].upper()}"
        existing = await db.fetch_one(
            "SELECT id FROM submissions WHERE response_id = ?",
            candidate,
        )
        if not existing:
            return candidate
    return f"RESP-{uuid.uuid4().hex[:10].upper()}"


async def get_form_or_404(db: PostgresDatabase, form_id: uuid.UUID) -> SimpleNamespace:
    row = await db.fetch_one("SELECT * FROM forms WHERE id = ?", str(form_id))
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Form with ID '{form_id}' not found.",
        )
    return form_from_row(row)


def assert_form_owner(form: SimpleNamespace, current_user: Any) -> None:
    if current_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required to access this form.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if getattr(current_user, "is_admin", False):
        return
    if form.owner_id is None or form.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access or modify this form.",
        )


async def assert_form_owner_by_id(
    db: PostgresDatabase, form_id: uuid.UUID, current_user: Any
) -> SimpleNamespace:
    form = await get_form_or_404(db, form_id)
    assert_form_owner(form, current_user)
    return form


async def assert_field_owner(
    db: PostgresDatabase,
    field_id: uuid.UUID,
    current_user: Any,
    expected_form_id: Optional[uuid.UUID] = None,
) -> SimpleNamespace:
    row = await db.fetch_one(
        """
        SELECT f.*
        FROM fields fld
        JOIN form_versions fv ON fv.id = fld.form_version_id
        JOIN forms f ON f.id = fv.form_id
        WHERE fld.id = ?
        LIMIT 1
        """,
        str(field_id),
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Field with ID '{field_id}' not found.",
        )
    form = form_from_row(row)
    if expected_form_id is not None and form.id != expected_form_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Field '{field_id}' does not belong to form '{expected_form_id}'.",
        )
    assert_form_owner(form, current_user)
    return form


async def assert_rule_owner(
    db: PostgresDatabase,
    rule_id: uuid.UUID,
    current_user: Any,
    expected_form_id: Optional[uuid.UUID] = None,
) -> SimpleNamespace:
    row = await db.fetch_one(
        """
        SELECT f.*
        FROM conditional_rules r
        JOIN form_versions fv ON fv.id = r.form_version_id
        JOIN forms f ON f.id = fv.form_id
        WHERE r.id = ?
        LIMIT 1
        """,
        str(rule_id),
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conditional rule with ID '{rule_id}' not found.",
        )
    form = form_from_row(row)
    if expected_form_id is not None and form.id != expected_form_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Rule '{rule_id}' does not belong to form '{expected_form_id}'.",
        )
    assert_form_owner(form, current_user)
    return form


async def _get_active_version(db: PostgresDatabase, form_id: uuid.UUID) -> SimpleNamespace:
    row = await db.fetch_one(
        """
        SELECT * FROM form_versions
        WHERE form_id = ?
        ORDER BY is_active DESC, version_number DESC
        LIMIT 1
        """,
        str(form_id),
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No version found for form '{form_id}'.",
        )
    return version_from_row(row)


async def _load_fields_with_options(
    db: PostgresDatabase, version_id: uuid.UUID
) -> List[SimpleNamespace]:
    field_rows = await db.fetch_all(
        """
        SELECT * FROM fields
        WHERE form_version_id = ?
        ORDER BY order_index ASC, created_at ASC
        """,
        str(version_id),
    )
    if not field_rows:
        return []

    opt_rows = await db.fetch_all(
        """
        SELECT * FROM field_options
        WHERE field_id IN (SELECT id FROM fields WHERE form_version_id = ?)
        ORDER BY order_index ASC, created_at ASC
        """,
        str(version_id),
    )
    options_by_field: Dict[str, List[SimpleNamespace]] = {}
    for opt_row in opt_rows:
        fid = str(opt_row["field_id"])
        options_by_field.setdefault(fid, []).append(option_from_row(opt_row))

    return [
        field_from_row(f_row, options_by_field.get(str(f_row["id"]), []))
        for f_row in field_rows
    ]


async def _load_rules(db: PostgresDatabase, version_id: uuid.UUID) -> List[SimpleNamespace]:
    rows = await db.fetch_all(
        """
        SELECT * FROM conditional_rules
        WHERE form_version_id = ?
        ORDER BY created_at ASC
        """,
        str(version_id),
    )
    return [rule_from_row(r) for r in rows]


def _serialize_field_response(field_ns: SimpleNamespace) -> Dict[str, Any]:
    return {
        "id": field_ns.id,
        "form_version_id": field_ns.form_version_id,
        "name": field_ns.name,
        "label": field_ns.label,
        "field_type": field_ns.field_type,
        "placeholder": field_ns.placeholder,
        "help_text": field_ns.help_text,
        "is_required": field_ns.is_required,
        "is_hidden": field_ns.is_hidden,
        "display_order": field_ns.order_index,
        "validation_config": field_ns.validation_config or {},
        "options": [
            {
                "id": o.id,
                "field_id": o.field_id,
                "label": o.label,
                "value": o.value,
                "order_index": o.order_index,
                "is_default": o.is_default,
            }
            for o in (field_ns.options or [])
        ],
    }


async def _ensure_draft_version(
    db: PostgresDatabase, form: SimpleNamespace, version: SimpleNamespace
) -> SimpleNamespace:
    if form.status == "archived" or version.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot modify an archived form.",
        )
    if version.status == "draft" and not version.is_published:
        return version
    if not version.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Historical versions are immutable.",
        )
    await create_new_draft(db, form.id)
    return await _get_active_version(db, form.id)


async def create_form(
    db: PostgresDatabase, form_in: FormCreate, owner_id: Optional[uuid.UUID] = None
) -> SimpleNamespace:
    form_id = str(uuid.uuid4())
    version_id = str(uuid.uuid4())
    slug = await _generate_unique_slug(db, form_in.title)
    now = utcnow()
    owner_str = str(owner_id) if owner_id else None

    await db.batch(
        [
            (
                """
                INSERT INTO forms (
                    id, title, description, owner_id, status, is_active,
                    retention_days, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'draft', TRUE, 90, ?, ?)
                """,
                (form_id, form_in.title, form_in.description, owner_str, now, now),
            ),
            (
                """
                INSERT INTO form_versions (
                    id, form_id, version_number, title, description, status,
                    shareable_slug, is_published, is_active, published_at,
                    created_at, updated_at
                ) VALUES (?, ?, 1, ?, ?, 'draft', ?, FALSE, TRUE, NULL, ?, ?)
                """,
                (version_id, form_id, form_in.title, form_in.description, slug, now, now),
            ),
        ]
    )

    form = await get_form_or_404(db, uuid.UUID(form_id))
    form.current_version_number = 1
    form.version_number = 1
    form.questions_count = 0
    return form


async def list_forms(
    db: PostgresDatabase,
    owner_id: Optional[uuid.UUID] = None,
    search: Optional[str] = None,
    status_filter: Optional[str] = None,
    is_admin: bool = False,
) -> List[FormResponse]:
    clauses = ["1=1"]
    params: List[Any] = []

    if not is_admin:
        if owner_id is None:
            return []
        clauses.append("f.owner_id = ?")
        params.append(str(owner_id))
    elif owner_id is not None:
        clauses.append("f.owner_id = ?")
        params.append(str(owner_id))

    if status_filter and status_filter.strip().lower() != "all":
        clauses.append("LOWER(f.status) = ?")
        params.append(status_filter.strip().lower())

    if search and search.strip():
        like_term = f"%{search.strip().lower()}%"
        clauses.append("(LOWER(f.title) LIKE ? OR LOWER(COALESCE(f.description, '')) LIKE ?)")
        params.extend([like_term, like_term])

    where_sql = " AND ".join(clauses)
    form_rows = await db.fetch_all(
        f"SELECT f.* FROM forms f WHERE {where_sql} ORDER BY f.updated_at DESC",
        *params,
    )
    if not form_rows:
        return []

    version_rows = await db.fetch_all(
        """
        SELECT id, form_id, version_number, is_active
        FROM form_versions
        ORDER BY is_active DESC, version_number DESC
        """
    )
    active_version_by_form: Dict[str, Dict[str, Any]] = {}
    for v_row in version_rows:
        fid = str(v_row["form_id"])
        if fid not in active_version_by_form:
            active_version_by_form[fid] = v_row

    count_rows = await db.fetch_all(
        "SELECT form_version_id, COUNT(*) AS cnt FROM fields GROUP BY form_version_id"
    )
    count_by_version = {str(r["form_version_id"]): int(r["cnt"]) for r in count_rows}

    results: List[FormResponse] = []
    for row in form_rows:
        f_ns = form_from_row(row)
        active_v = active_version_by_form.get(str(f_ns.id))
        v_num = int(active_v["version_number"]) if active_v else 1
        q_cnt = count_by_version.get(str(active_v["id"]), 0) if active_v else 0
        results.append(
            FormResponse(
                id=f_ns.id,
                title=f_ns.title,
                description=f_ns.description,
                status=f_ns.status,
                owner_id=f_ns.owner_id,
                is_active=f_ns.is_active,
                created_at=f_ns.created_at,
                updated_at=f_ns.updated_at,
                current_version_number=v_num,
                version_number=v_num,
                questions_count=q_cnt,
                retention_days=f_ns.retention_days,
            )
        )
    return results


async def get_form_schema(db: PostgresDatabase, form_id: uuid.UUID) -> FormDetailResponse:
    form = await get_form_or_404(db, form_id)
    version = await _get_active_version(db, form.id)
    fields = await _load_fields_with_options(db, version.id)
    rules = await _load_rules(db, version.id)

    return FormDetailResponse(
        id=form.id,
        title=version.title or form.title,
        description=version.description if version.description is not None else form.description,
        status=form.status,
        owner_id=form.owner_id,
        is_active=form.is_active,
        created_at=form.created_at,
        updated_at=form.updated_at,
        current_version_number=version.version_number,
        version_number=version.version_number,
        questions_count=len(fields),
        retention_days=form.retention_days,
        version_id=version.id,
        shareable_slug=version.shareable_slug,
        fields=[_serialize_field_response(f) for f in fields],
        conditional_rules=[
            {
                "id": r.id,
                "name": r.name,
                "trigger_field_id": r.trigger_field_id,
                "operator": r.operator,
                "comparison_value": r.comparison_value,
                "target_field_id": r.target_field_id,
                "action": r.action,
            }
            for r in rules
        ],
    )


async def update_form(
    db: PostgresDatabase, form_id: uuid.UUID, form_in: FormUpdate
) -> SimpleNamespace:
    form = await get_form_or_404(db, form_id)
    if form.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot modify an archived form.",
        )

    version = await _get_active_version(db, form.id)
    version = await _ensure_draft_version(db, form, version)

    new_title = form_in.title if form_in.title is not None else form.title
    new_desc = form_in.description if form_in.description is not None else form.description
    now = utcnow()

    await db.batch(
        [
            (
                "UPDATE forms SET title = ?, description = ?, updated_at = ? WHERE id = ?",
                (new_title, new_desc, now, str(form.id)),
            ),
            (
                "UPDATE form_versions SET title = ?, description = ?, updated_at = ? WHERE id = ?",
                (new_title, new_desc, now, str(version.id)),
            ),
        ]
    )

    updated = await get_form_or_404(db, form.id)
    cnt_row = await db.fetch_one(
        "SELECT COUNT(*) AS cnt FROM fields WHERE form_version_id = ?",
        str(version.id),
    )
    updated.current_version_number = version.version_number
    updated.version_number = version.version_number
    updated.questions_count = int(cnt_row["cnt"]) if cnt_row else 0
    return updated


async def archive_form(db: PostgresDatabase, form_id: uuid.UUID) -> SimpleNamespace:
    form = await get_form_or_404(db, form_id)
    now = utcnow()
    await db.execute(
        "UPDATE forms SET status = 'archived', updated_at = ? WHERE id = ?",
        now,
        str(form.id),
    )
    updated = await get_form_or_404(db, form.id)
    version = await _get_active_version(db, form.id)
    cnt_row = await db.fetch_one(
        "SELECT COUNT(*) AS cnt FROM fields WHERE form_version_id = ?",
        str(version.id),
    )
    updated.current_version_number = version.version_number
    updated.version_number = version.version_number
    updated.questions_count = int(cnt_row["cnt"]) if cnt_row else 0
    return updated


async def add_field(
    db: PostgresDatabase, form_id: uuid.UUID, field_in: FieldCreate
) -> Dict[str, Any]:
    form = await get_form_or_404(db, form_id)
    if form.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot add fields to an archived form.",
        )

    version = await _get_active_version(db, form.id)
    version = await _ensure_draft_version(db, form, version)

    existing_rows = await db.fetch_all(
        "SELECT name, order_index FROM fields WHERE form_version_id = ?",
        str(version.id),
    )
    existing_names = {r["name"] for r in existing_rows}
    max_order = max((int(r["order_index"]) for r in existing_rows), default=-1)
    order_index = (
        field_in.display_order if field_in.display_order is not None else max_order + 1
    )

    desired_name = (
        _generate_safe_name(field_in.name)
        if field_in.name
        else _generate_safe_name(field_in.label)
    )
    unique_name = _ensure_unique_field_name(desired_name, existing_names)

    field_id = str(uuid.uuid4())
    now = utcnow()
    validation_json = json.dumps(field_in.validation_config or {})

    statements: List[Tuple[str, Tuple[Any, ...]]] = [
        (
            """
            INSERT INTO fields (
                id, form_version_id, name, label, field_type, placeholder,
                help_text, is_required, is_hidden, order_index,
                validation_config, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                field_id,
                str(version.id),
                unique_name,
                field_in.label,
                field_in.field_type,
                field_in.placeholder,
                field_in.help_text,
                field_in.is_required,
                field_in.is_hidden,
                order_index,
                validation_json,
                now,
                now,
            ),
        )
    ]

    if field_in.options:
        for idx, opt in enumerate(field_in.options):
            opt_id = str(uuid.uuid4())
            statements.append(
                (
                    """
                    INSERT INTO field_options (
                        id, field_id, label, value, order_index, is_default,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        opt_id,
                        field_id,
                        opt.label,
                        opt.value,
                        opt.order_index if opt.order_index is not None else idx,
                        opt.is_default,
                        now,
                        now,
                    ),
                )
            )

    statements.append(
        ("UPDATE forms SET updated_at = ? WHERE id = ?", (now, str(form.id)))
    )
    await db.batch(statements)

    field_row = await db.fetch_one("SELECT * FROM fields WHERE id = ?", field_id)
    opt_rows = await db.fetch_all(
        "SELECT * FROM field_options WHERE field_id = ? ORDER BY order_index ASC",
        field_id,
    )
    field_ns = field_from_row(field_row, [option_from_row(o) for o in opt_rows])
    return _serialize_field_response(field_ns)


async def update_field(
    db: PostgresDatabase, field_id: uuid.UUID, field_in: FieldUpdate
) -> Dict[str, Any]:
    field_row = await db.fetch_one("SELECT * FROM fields WHERE id = ?", str(field_id))
    if not field_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Field with ID '{field_id}' not found.",
        )

    v_row = await db.fetch_one(
        "SELECT * FROM form_versions WHERE id = ?", str(field_row["form_version_id"])
    )
    if not v_row:
        raise HTTPException(status_code=404, detail="Form version not found.")
    version = version_from_row(v_row)
    parent_form = await get_form_or_404(db, version.form_id)
    draft_version = await _ensure_draft_version(db, parent_form, version)
    if draft_version.id != version.id:
        cloned = await db.fetch_one(
            "SELECT * FROM fields WHERE form_version_id = ? AND name = ?",
            str(draft_version.id),
            field_row["name"],
        )
        if not cloned:
            raise HTTPException(status_code=404, detail="Cloned draft field not found.")
        field_row = cloned
        field_id = uuid.UUID(str(cloned["id"]))
        version = draft_version

    new_label = field_in.label if field_in.label is not None else field_row["label"]
    new_type = (
        field_in.field_type.strip().lower()
        if field_in.field_type is not None
        else field_row["field_type"]
    )
    new_placeholder = (
        field_in.placeholder
        if field_in.placeholder is not None
        else field_row.get("placeholder")
    )
    new_help = (
        field_in.help_text
        if field_in.help_text is not None
        else field_row.get("help_text")
    )
    new_required = (
        field_in.is_required
        if field_in.is_required is not None
        else to_bool(field_row.get("is_required", 0))
    )
    new_hidden = (
        field_in.is_hidden
        if field_in.is_hidden is not None
        else to_bool(field_row.get("is_hidden", 0))
    )
    new_order = (
        field_in.display_order
        if field_in.display_order is not None
        else int(field_row.get("order_index", 0))
    )
    new_vc = (
        field_in.validation_config
        if field_in.validation_config is not None
        else (parse_json(field_row.get("validation_config"), {}) or {})
    )
    now = utcnow()

    statements: List[Tuple[str, Tuple[Any, ...]]] = [
        (
            """
            UPDATE fields SET
                label = ?, field_type = ?, placeholder = ?, help_text = ?,
                is_required = ?, is_hidden = ?, order_index = ?,
                validation_config = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_label,
                new_type,
                new_placeholder,
                new_help,
                new_required,
                new_hidden,
                new_order,
                json.dumps(new_vc),
                now,
                str(field_id),
            ),
        )
    ]

    if field_in.options is not None:
        statements.append(
            ("DELETE FROM field_options WHERE field_id = ?", (str(field_id),))
        )
        for idx, opt in enumerate(field_in.options):
            statements.append(
                (
                    """
                    INSERT INTO field_options (
                        id, field_id, label, value, order_index, is_default,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        str(field_id),
                        opt.label,
                        opt.value,
                        opt.order_index if opt.order_index is not None else idx,
                        opt.is_default,
                        now,
                        now,
                    ),
                )
            )

    statements.append(
        ("UPDATE forms SET updated_at = ? WHERE id = ?", (now, str(version.form_id)))
    )
    await db.batch(statements)

    updated_row = await db.fetch_one("SELECT * FROM fields WHERE id = ?", str(field_id))
    opt_rows = await db.fetch_all(
        "SELECT * FROM field_options WHERE field_id = ? ORDER BY order_index ASC",
        str(field_id),
    )
    field_ns = field_from_row(updated_row, [option_from_row(o) for o in opt_rows])
    return _serialize_field_response(field_ns)


async def remove_field(db: PostgresDatabase, field_id: uuid.UUID) -> Dict[str, str]:
    field_row = await db.fetch_one("SELECT * FROM fields WHERE id = ?", str(field_id))
    if not field_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Field with ID '{field_id}' not found.",
        )

    v_row = await db.fetch_one(
        "SELECT * FROM form_versions WHERE id = ?", str(field_row["form_version_id"])
    )
    if not v_row:
        raise HTTPException(status_code=404, detail="Form version not found.")
    version = version_from_row(v_row)
    parent_form = await get_form_or_404(db, version.form_id)
    draft_version = await _ensure_draft_version(db, parent_form, version)
    if draft_version.id != version.id:
        cloned = await db.fetch_one(
            "SELECT * FROM fields WHERE form_version_id = ? AND name = ?",
            str(draft_version.id),
            field_row["name"],
        )
        if not cloned:
            raise HTTPException(status_code=404, detail="Cloned draft field not found.")
        field_row = cloned
        field_id = uuid.UUID(str(cloned["id"]))
        version = draft_version

    now = utcnow()
    await db.batch(
        [
            (
                "DELETE FROM conditional_rules WHERE trigger_field_id = ? OR target_field_id = ?",
                (str(field_id), str(field_id)),
            ),
            ("DELETE FROM field_options WHERE field_id = ?", (str(field_id),)),
            ("DELETE FROM fields WHERE id = ?", (str(field_id),)),
            ("UPDATE forms SET updated_at = ? WHERE id = ?", (now, str(version.form_id))),
        ]
    )
    return {"message": f"Field '{field_id}' removed successfully."}


async def reorder_fields(
    db: PostgresDatabase, form_id: uuid.UUID, reorder_in: FieldReorderRequest
) -> FormDetailResponse:
    form = await get_form_or_404(db, form_id)
    version = await _get_active_version(db, form.id)
    version = await _ensure_draft_version(db, form, version)

    now = utcnow()
    statements: List[Tuple[str, Tuple[Any, ...]]] = []

    reorder_items: List[Tuple[str, int]] = []
    if reorder_in.items:
        reorder_items = [(str(item.field_id), item.display_order) for item in reorder_in.items]
    elif reorder_in.field_ids:
        reorder_items = [(str(fid), idx) for idx, fid in enumerate(reorder_in.field_ids)]

    if reorder_items:
        # Map old field IDs to cloned field IDs if _ensure_draft_version branched a published form
        current_fields = await db.fetch_all(
            "SELECT id, name FROM fields WHERE form_version_id = ?", str(version.id)
        )
        id_set = {str(r["id"]) for r in current_fields}
        name_to_id = {r["name"]: str(r["id"]) for r in current_fields}

        for fid_str, order_val in reorder_items:
            target_fid = fid_str
            if target_fid not in id_set:
                orig = await db.fetch_one("SELECT name FROM fields WHERE id = ?", fid_str)
                if orig and orig["name"] in name_to_id:
                    target_fid = name_to_id[orig["name"]]
            statements.append(
                (
                    "UPDATE fields SET order_index = ?, updated_at = ? WHERE id = ? AND form_version_id = ?",
                    (order_val, now, target_fid, str(version.id)),
                )
            )

    if statements:
        statements.append(
            ("UPDATE forms SET updated_at = ? WHERE id = ?", (now, str(form.id)))
        )
        await db.batch(statements)

    return await get_form_schema(db, form.id)


async def create_conditional_rule(
    db: PostgresDatabase, form_id: uuid.UUID, rule_in: ConditionalRuleCreate
) -> SimpleNamespace:
    form = await get_form_or_404(db, form_id)
    version = await _get_active_version(db, form.id)
    version = await _ensure_draft_version(db, form, version)

    trigger_row = await db.fetch_one(
        "SELECT id FROM fields WHERE id = ? AND form_version_id = ?",
        str(rule_in.trigger_field_id),
        str(version.id),
    )
    target_row = await db.fetch_one(
        "SELECT id FROM fields WHERE id = ? AND form_version_id = ?",
        str(rule_in.target_field_id),
        str(version.id),
    )
    if not trigger_row or not target_row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both trigger_field_id and target_field_id must belong to the active draft form version.",
        )

    rule_id = str(uuid.uuid4())
    now = utcnow()
    await db.batch(
        [
            (
                """
                INSERT INTO conditional_rules (
                    id, form_version_id, name, trigger_field_id, operator,
                    comparison_value, target_field_id, action, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rule_id,
                    str(version.id),
                    rule_in.name,
                    str(rule_in.trigger_field_id),
                    rule_in.operator,
                    rule_in.comparison_value,
                    str(rule_in.target_field_id),
                    rule_in.action,
                    now,
                    now,
                ),
            ),
            ("UPDATE forms SET updated_at = ? WHERE id = ?", (now, str(form.id))),
        ]
    )

    row = await db.fetch_one("SELECT * FROM conditional_rules WHERE id = ?", rule_id)
    return rule_from_row(row)


async def get_form_rules(db: PostgresDatabase, form_id: uuid.UUID) -> List[SimpleNamespace]:
    form = await get_form_or_404(db, form_id)
    version = await _get_active_version(db, form.id)
    return await _load_rules(db, version.id)


async def update_conditional_rule(
    db: PostgresDatabase, rule_id: uuid.UUID, rule_in: ConditionalRuleUpdate
) -> SimpleNamespace:
    row = await db.fetch_one(
        "SELECT * FROM conditional_rules WHERE id = ?", str(rule_id)
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conditional rule '{rule_id}' not found.",
        )

    v_row = await db.fetch_one(
        "SELECT * FROM form_versions WHERE id = ?", str(row["form_version_id"])
    )
    version = version_from_row(v_row)
    parent_form = await get_form_or_404(db, version.form_id)
    draft_version = await _ensure_draft_version(db, parent_form, version)
    if draft_version.id != version.id:
        old_trig = await db.fetch_one("SELECT name FROM fields WHERE id = ?", str(row["trigger_field_id"]))
        old_targ = await db.fetch_one("SELECT name FROM fields WHERE id = ?", str(row["target_field_id"]))
        new_fields = await db.fetch_all("SELECT id, name FROM fields WHERE form_version_id = ?", str(draft_version.id))
        by_name = {f["name"]: str(f["id"]) for f in new_fields}
        if old_trig and old_targ and old_trig["name"] in by_name and old_targ["name"] in by_name:
            cloned_rule = await db.fetch_one(
                """
                SELECT * FROM conditional_rules
                WHERE form_version_id = ? AND trigger_field_id = ? AND target_field_id = ?
                  AND operator = ? AND action = ?
                LIMIT 1
                """,
                str(draft_version.id),
                by_name[old_trig["name"]],
                by_name[old_targ["name"]],
                row["operator"],
                row["action"],
            )
            if cloned_rule:
                row = cloned_rule
                rule_id = uuid.UUID(str(cloned_rule["id"]))
        version = draft_version

    new_trigger = (
        str(rule_in.trigger_field_id)
        if rule_in.trigger_field_id is not None
        else row["trigger_field_id"]
    )
    new_target = (
        str(rule_in.target_field_id)
        if rule_in.target_field_id is not None
        else row["target_field_id"]
    )
    if new_trigger == new_target:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A conditional rule cannot target itself.",
        )

    trigger_ok = await db.fetch_one(
        "SELECT id FROM fields WHERE id = ? AND form_version_id = ?",
        new_trigger,
        str(version.id),
    )
    target_ok = await db.fetch_one(
        "SELECT id FROM fields WHERE id = ? AND form_version_id = ?",
        new_target,
        str(version.id),
    )
    if not trigger_ok or not target_ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="trigger_field_id and target_field_id must belong to this form version.",
        )

    now = utcnow()
    await db.batch(
        [
            (
                """
                UPDATE conditional_rules SET
                    name = ?, trigger_field_id = ?, operator = ?,
                    comparison_value = ?, target_field_id = ?, action = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    rule_in.name if rule_in.name is not None else row.get("name"),
                    new_trigger,
                    rule_in.operator if rule_in.operator is not None else row["operator"],
                    rule_in.comparison_value
                    if rule_in.comparison_value is not None
                    else row.get("comparison_value"),
                    new_target,
                    rule_in.action if rule_in.action is not None else row["action"],
                    now,
                    str(rule_id),
                ),
            ),
            ("UPDATE forms SET updated_at = ? WHERE id = ?", (now, str(version.form_id))),
        ]
    )

    updated = await db.fetch_one(
        "SELECT * FROM conditional_rules WHERE id = ?", str(rule_id)
    )
    return rule_from_row(updated)


async def delete_conditional_rule(
    db: PostgresDatabase, rule_id: uuid.UUID
) -> Dict[str, str]:
    row = await db.fetch_one(
        "SELECT * FROM conditional_rules WHERE id = ?", str(rule_id)
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conditional rule '{rule_id}' not found.",
        )

    v_row = await db.fetch_one(
        "SELECT * FROM form_versions WHERE id = ?", str(row["form_version_id"])
    )
    version = version_from_row(v_row)
    parent_form = await get_form_or_404(db, version.form_id)
    draft_version = await _ensure_draft_version(db, parent_form, version)
    if draft_version.id != version.id:
        old_trig = await db.fetch_one("SELECT name FROM fields WHERE id = ?", str(row["trigger_field_id"]))
        old_targ = await db.fetch_one("SELECT name FROM fields WHERE id = ?", str(row["target_field_id"]))
        new_fields = await db.fetch_all("SELECT id, name FROM fields WHERE form_version_id = ?", str(draft_version.id))
        by_name = {f["name"]: str(f["id"]) for f in new_fields}
        if old_trig and old_targ and old_trig["name"] in by_name and old_targ["name"] in by_name:
            cloned_rule = await db.fetch_one(
                """
                SELECT * FROM conditional_rules
                WHERE form_version_id = ? AND trigger_field_id = ? AND target_field_id = ?
                  AND operator = ? AND action = ?
                LIMIT 1
                """,
                str(draft_version.id),
                by_name[old_trig["name"]],
                by_name[old_targ["name"]],
                row["operator"],
                row["action"],
            )
            if cloned_rule:
                row = cloned_rule
                rule_id = uuid.UUID(str(cloned_rule["id"]))
        version = draft_version

    now = utcnow()
    await db.batch(
        [
            ("DELETE FROM conditional_rules WHERE id = ?", (str(rule_id),)),
            ("UPDATE forms SET updated_at = ? WHERE id = ?", (now, str(version.form_id))),
        ]
    )
    return {"message": f"Conditional rule '{rule_id}' deleted successfully."}


async def publish_form(db: PostgresDatabase, form_id: uuid.UUID) -> FormDetailResponse:
    form = await get_form_or_404(db, form_id)
    if form.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot publish an archived form.",
        )

    version = await _get_active_version(db, form.id)
    cnt_row = await db.fetch_one(
        "SELECT COUNT(*) AS cnt FROM fields WHERE form_version_id = ?",
        str(version.id),
    )
    if not cnt_row or int(cnt_row["cnt"]) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot publish a form with zero fields. Add at least one question first.",
        )

    now = utcnow()
    await db.batch(
        [
            (
                "UPDATE form_versions SET is_active = FALSE WHERE form_id = ? AND id != ?",
                (str(form.id), str(version.id)),
            ),
            (
                """
                UPDATE form_versions
                SET status = 'published', is_published = TRUE, is_active = TRUE,
                    published_at = COALESCE(published_at, ?), updated_at = ?
                WHERE id = ?
                """,
                (now, now, str(version.id)),
            ),
            (
                "UPDATE forms SET status = 'published', updated_at = ? WHERE id = ?",
                (now, str(form.id)),
            ),
        ]
    )
    return await get_form_schema(db, form.id)


async def create_new_draft(db: PostgresDatabase, form_id: uuid.UUID) -> FormDetailResponse:
    form = await get_form_or_404(db, form_id)
    if form.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot create a new draft from an archived form.",
        )

    active_version = await _get_active_version(db, form.id)
    if active_version.status == "draft" and not active_version.is_published:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An active draft version already exists for this form.",
        )

    max_row = await db.fetch_one(
        "SELECT MAX(version_number) AS max_v FROM form_versions WHERE form_id = ?",
        str(form.id),
    )
    next_version_number = (int(max_row["max_v"]) if max_row and max_row["max_v"] else 0) + 1
    new_version_id = str(uuid.uuid4())
    new_slug = await _generate_unique_slug(db, active_version.title or form.title)
    now = utcnow()

    old_fields = await _load_fields_with_options(db, active_version.id)
    old_rules = await _load_rules(db, active_version.id)

    statements: List[Tuple[str, Tuple[Any, ...]]] = [
        ("UPDATE form_versions SET is_active = FALSE WHERE form_id = ?", (str(form.id),)),
        (
            """
            INSERT INTO form_versions (
                id, form_id, version_number, title, description, status,
                shareable_slug, is_published, is_active, published_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'draft', ?, FALSE, TRUE, NULL, ?, ?)
            """,
            (
                new_version_id,
                str(form.id),
                next_version_number,
                active_version.title or form.title,
                active_version.description
                if active_version.description is not None
                else form.description,
                new_slug,
                now,
                now,
            ),
        ),
    ]

    field_id_map: Dict[str, str] = {}
    for f in old_fields:
        new_fid = str(uuid.uuid4())
        field_id_map[str(f.id)] = new_fid
        statements.append(
            (
                """
                INSERT INTO fields (
                    id, form_version_id, name, label, field_type, placeholder,
                    help_text, is_required, is_hidden, order_index,
                    validation_config, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_fid,
                    new_version_id,
                    f.name,
                    f.label,
                    f.field_type,
                    f.placeholder,
                    f.help_text,
                    f.is_required,
                    f.is_hidden,
                    f.order_index,
                    json.dumps(f.validation_config or {}),
                    now,
                    now,
                ),
            )
        )
        for opt in f.options or []:
            statements.append(
                (
                    """
                    INSERT INTO field_options (
                        id, field_id, label, value, order_index, is_default,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        new_fid,
                        opt.label,
                        opt.value,
                        opt.order_index,
                        opt.is_default,
                        now,
                        now,
                    ),
                )
            )

    for r in old_rules:
        mapped_trigger = field_id_map.get(str(r.trigger_field_id))
        mapped_target = field_id_map.get(str(r.target_field_id))
        if mapped_trigger and mapped_target:
            statements.append(
                (
                    """
                    INSERT INTO conditional_rules (
                        id, form_version_id, name, trigger_field_id, operator,
                        comparison_value, target_field_id, action, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        new_version_id,
                        r.name,
                        mapped_trigger,
                        r.operator,
                        r.comparison_value,
                        mapped_target,
                        r.action,
                        now,
                        now,
                    ),
                )
            )

    statements.append(
        (
            "UPDATE forms SET status = 'draft', updated_at = ? WHERE id = ?",
            (now, str(form.id)),
        )
    )
    await db.batch(statements)
    return await get_form_schema(db, form.id)


async def get_form_versions(
    db: PostgresDatabase, form_id: uuid.UUID
) -> List[FormVersionSummary]:
    form = await get_form_or_404(db, form_id)
    rows = await db.fetch_all(
        """
        SELECT * FROM form_versions
        WHERE form_id = ?
        ORDER BY version_number DESC
        """,
        str(form.id),
    )
    return [FormVersionSummary.model_validate(version_from_row(r)) for r in rows]


async def get_version_detail(
    db: PostgresDatabase, form_id: uuid.UUID, version_id_or_number: str
) -> FormVersionDetailResponse:
    form = await get_form_or_404(db, form_id)
    row = None
    try:
        parsed_uuid = uuid.UUID(str(version_id_or_number))
        row = await db.fetch_one(
            "SELECT * FROM form_versions WHERE form_id = ? AND id = ?",
            str(form.id),
            str(parsed_uuid),
        )
    except (ValueError, TypeError):
        if str(version_id_or_number).isdigit():
            row = await db.fetch_one(
                "SELECT * FROM form_versions WHERE form_id = ? AND version_number = ?",
                str(form.id),
                int(version_id_or_number),
            )

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Version '{version_id_or_number}' not found for form '{form_id}'.",
        )

    version = version_from_row(row)
    fields = await _load_fields_with_options(db, version.id)
    rules = await _load_rules(db, version.id)

    return FormVersionDetailResponse(
        id=version.id,
        form_id=version.form_id,
        version_number=version.version_number,
        title=version.title,
        description=version.description,
        status=version.status,
        is_active=version.is_active,
        is_published=version.is_published,
        published_at=version.published_at,
        shareable_slug=version.shareable_slug,
        created_at=version.created_at,
        fields=[_serialize_field_response(f) for f in fields],
        conditional_rules=[
            {
                "id": r.id,
                "name": r.name,
                "trigger_field_id": r.trigger_field_id,
                "operator": r.operator,
                "comparison_value": r.comparison_value,
                "target_field_id": r.target_field_id,
                "action": r.action,
            }
            for r in rules
        ],
    )


async def generate_shareable_link(
    db: PostgresDatabase, form_id: uuid.UUID
) -> GenerateLinkResponse:
    form = await get_form_or_404(db, form_id)
    if form.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot generate public link for an archived form.",
        )

    row = await db.fetch_one(
        """
        SELECT * FROM form_versions
        WHERE form_id = ? AND is_published = TRUE
        ORDER BY is_active DESC, version_number DESC
        LIMIT 1
        """,
        str(form.id),
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Form must be published before generating a shareable link.",
        )

    version = version_from_row(row)
    return GenerateLinkResponse(
        form_id=form.id,
        version_id=version.id,
        version_number=version.version_number,
        shareable_slug=version.shareable_slug,
        public_url=f"{settings.APP_FRONTEND_URL}?public={version.shareable_slug}",
    )


async def _get_published_version_by_slug(
    db: PostgresDatabase, slug: str
) -> SimpleNamespace:
    row = await db.fetch_one(
        """
        SELECT fv.*, f.status AS parent_form_status
        FROM form_versions fv
        JOIN forms f ON f.id = fv.form_id
        WHERE fv.shareable_slug = ?
        LIMIT 1
        """,
        slug,
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Public form not found or is not currently published.",
        )
    if row.get("parent_form_status") == "archived" or row.get("status") == "archived":
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This form has been archived and is no longer accepting submissions.",
        )
    if row.get("parent_form_status") != "published" or not to_bool(row.get("is_published", 0)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This form is not currently published or accepting submissions.",
        )
    latest_pub = await db.fetch_one(
        """
        SELECT * FROM form_versions
        WHERE form_id = ? AND is_published = TRUE
        ORDER BY is_active DESC, version_number DESC
        LIMIT 1
        """,
        str(row["form_id"]),
    )
    if not latest_pub:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Public form not found or is not currently published.",
        )
    return version_from_row(latest_pub)


async def get_public_form_by_slug(
    db: PostgresDatabase, slug: str
) -> PublicFormResponse:
    version = await _get_published_version_by_slug(db, slug)
    fields = await _load_fields_with_options(db, version.id)
    rules = await _load_rules(db, version.id)

    return PublicFormResponse(
        title=version.title,
        description=version.description,
        version_number=version.version_number,
        shareable_slug=version.shareable_slug,
        fields=[
            PublicField(
                id=f.id,
                name=f.name,
                label=f.label,
                field_type=f.field_type,
                placeholder=f.placeholder,
                help_text=f.help_text,
                is_required=f.is_required,
                display_order=f.order_index,
                validation_config=f.validation_config or {},
                options=[
                    PublicFieldOption(
                        label=o.label,
                        value=o.value,
                        order_index=o.order_index,
                        is_default=o.is_default,
                    )
                    for o in (f.options or [])
                ],
            )
            for f in fields
        ],
        conditional_rules=[
            PublicRule(
                trigger_field_id=r.trigger_field_id,
                operator=r.operator,
                comparison_value=r.comparison_value,
                target_field_id=r.target_field_id,
                action=r.action,
            )
            for r in rules
        ],
    )


async def start_public_session(
    db: PostgresDatabase,
    slug: str,
    respondent_ip: Optional[str] = None,
    user_agent: Optional[str] = None,
    submitted_by_id: Optional[uuid.UUID] = None,
) -> PublicStartResponse:
    version = await _get_published_version_by_slug(db, slug)
    session_id = uuid.uuid4()
    token = str(uuid.uuid4())
    now_dt = datetime.now(timezone.utc)

    await db.execute(
        """
        INSERT INTO submissions (
            id, form_version_id, submitted_by_id, status, respondent_ip,
            user_agent, started_at, submitted_at, completion_time_seconds,
            response_id, is_archived, archived_at, created_at, updated_at
        ) VALUES (?, ?, ?, 'in_progress', ?, ?, ?, NULL, NULL, NULL, FALSE, NULL, ?, ?)
        """,
        str(session_id),
        str(version.id),
        str(submitted_by_id) if submitted_by_id else None,
        respondent_ip,
        user_agent,
        now_dt,
        now_dt,
        now_dt,
    )

    return PublicStartResponse(
        session_id=session_id,
        submission_token=token,
        version_id=version.id,
        status="in_progress",
        started_at=now_dt,
    )


def _split_response_storage(field_type: str, value: Any) -> Tuple[Optional[str], Optional[float], Optional[str]]:
    if value is None:
        return None, None, None

    ftype = field_type.lower()
    if ftype in ("number", "rating"):
        try:
            num_val = float(value)
            return str(value), num_val, None
        except (ValueError, TypeError):
            return str(value), None, None

    if isinstance(value, (list, dict)):
        return json.dumps(value), None, json.dumps(value)

    return str(value), None, None


async def submit_public_response(
    db: PostgresDatabase,
    slug: str,
    submission_in: PublicSubmissionCreate,
    respondent_ip: Optional[str] = None,
    user_agent: Optional[str] = None,
    submitted_by_id: Optional[uuid.UUID] = None,
):
    version = await _get_published_version_by_slug(db, slug)
    fields = await _load_fields_with_options(db, version.id)
    rules = await _load_rules(db, version.id)

    field_by_id = {f.id: f for f in fields}
    submitted_values: Dict[uuid.UUID, Any] = {}
    for item in submission_in.responses:
        if item.field_id not in field_by_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown field ID '{item.field_id}' for form version '{version.id}'.",
            )
        submitted_values[item.field_id] = item.value

    visibility_map, required_map = compute_form_state(rules, fields, submitted_values)

    errors: Dict[str, str] = {}
    verified_file_claims: List[Tuple[str, str]] = []
    for field in fields:
        is_vis = visibility_map.get(field.id, not field.is_hidden)
        is_req = required_map.get(field.id, field.is_required)
        val = submitted_values.get(field.id)
        err = validate_field_value(field, val, is_required=is_req, is_visible=is_vis)
        if err:
            errors[str(field.id)] = err
            continue
        if is_vis and field.field_type.lower() == "file_upload" and val is not None and str(val).strip():
            file_lookup = str(val).strip()
            file_row = await db.fetch_one(
                """
                SELECT id, form_id, submission_id FROM uploaded_files
                WHERE id = ? OR file_path = ? OR stored_name = ?
                LIMIT 1
                """,
                file_lookup,
                file_lookup,
                file_lookup,
            )
            if (
                not file_row
                or file_row.get("submission_id") is not None
                or (
                    file_row.get("form_id") is not None
                    and str(file_row["form_id"]) != str(version.form_id)
                )
            ):
                errors[str(field.id)] = "Uploaded file reference is invalid or has already been claimed. Please upload the file again."
            else:
                verified_file_claims.append((str(field.id), str(file_row["id"])))

    if errors:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": "Form validation failed.", "errors": errors},
        )

    now_dt = datetime.now(timezone.utc)
    response_id = await _generate_unique_response_id(db)

    existing_session = None
    if submission_in.session_id:
        existing_session = await db.fetch_one(
            """
            SELECT * FROM submissions
            WHERE id = ? AND form_version_id = ? AND status = 'in_progress'
            """,
            str(submission_in.session_id),
            str(version.id),
        )

    completion_seconds = submission_in.completion_time_seconds
    if completion_seconds is None and existing_session and existing_session.get("started_at"):
        started_dt = parse_dt(existing_session["started_at"])
        if started_dt:
            completion_seconds = max(0, int((now_dt - started_dt).total_seconds()))

    statements: List[Tuple[str, Tuple[Any, ...]]] = []
    if existing_session:
        submission_id = str(existing_session["id"])
        statements.append(
            (
                """
                UPDATE submissions SET
                    status = 'submitted',
                    submitted_at = ?,
                    completion_time_seconds = ?,
                    response_id = ?,
                    respondent_ip = COALESCE(respondent_ip, ?),
                    user_agent = COALESCE(user_agent, ?),
                    submitted_by_id = COALESCE(submitted_by_id, ?),
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    now_dt,
                    completion_seconds,
                    response_id,
                    respondent_ip,
                    user_agent,
                    str(submitted_by_id) if submitted_by_id else None,
                    now_dt,
                    submission_id,
                ),
            )
        )
        statements.append(
            ("DELETE FROM response_values WHERE submission_id = ?", (submission_id,))
        )
    else:
        submission_id = str(uuid.uuid4())
        statements.append(
            (
                """
                INSERT INTO submissions (
                    id, form_version_id, submitted_by_id, status, respondent_ip,
                    user_agent, started_at, submitted_at, completion_time_seconds,
                    response_id, is_archived, archived_at, created_at, updated_at
                ) VALUES (?, ?, ?, 'submitted', ?, ?, ?, ?, ?, ?, FALSE, NULL, ?, ?)
                """,
                (
                    submission_id,
                    str(version.id),
                    str(submitted_by_id) if submitted_by_id else None,
                    respondent_ip,
                    user_agent,
                    now_dt,
                    now_dt,
                    completion_seconds,
                    response_id,
                    now_dt,
                    now_dt,
                ),
            )
        )

    claimed_file_by_field = dict(verified_file_claims)
    for field in fields:
        is_vis = visibility_map.get(field.id, not field.is_hidden)
        if not is_vis or field.id not in submitted_values:
            continue
        raw_val = submitted_values[field.id]
        if raw_val is None or raw_val == "" or raw_val == []:
            continue

        val_text, val_num, val_json = _split_response_storage(field.field_type, raw_val)
        statements.append(
            (
                """
                INSERT INTO response_values (
                    id, submission_id, field_id, value_text, value_number,
                    value_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    submission_id,
                    str(field.id),
                    val_text,
                    val_num,
                    val_json,
                    now_dt,
                    now_dt,
                ),
            )
        )

        if field.field_type.lower() == "file_upload":
            claimed_id = claimed_file_by_field.get(str(field.id))
            if claimed_id:
                statements.append(
                    (
                        """
                        UPDATE uploaded_files
                        SET submission_id = ?, form_id = COALESCE(form_id, ?), updated_at = ?
                        WHERE id = ? AND submission_id IS NULL
                        """,
                        (submission_id, str(version.form_id), now_dt, claimed_id),
                    )
                )

    await db.batch(statements)

    return PublicSubmissionResponse(
        submission_id=uuid.UUID(submission_id),
        response_id=response_id,
        status="submitted",
        submitted_at=now_dt,
        completion_time_seconds=completion_seconds,
        message="Form submitted successfully.",
    )


async def get_form_submissions(
    db: PostgresDatabase, form_id: uuid.UUID, current_user: Any = None
) -> FormSubmissionsListResponse:
    form = await get_form_or_404(db, form_id)
    assert_form_owner(form, current_user)

    sub_rows = await db.fetch_all(
        """
        SELECT s.*, fv.version_number
        FROM submissions s
        JOIN form_versions fv ON fv.id = s.form_version_id
        WHERE fv.form_id = ? AND s.status = 'submitted'
        ORDER BY COALESCE(s.submitted_at, s.created_at) DESC
        """,
        str(form.id),
    )

    if not sub_rows:
        return FormSubmissionsListResponse(
            form_id=form.id,
            form_title=form.title,
            total_submissions=0,
            average_completion_time_seconds=None,
            submissions=[],
        )

    sub_ids = string_array_param(r["id"] for r in sub_rows)
    rv_rows = await db.fetch_all(
        """
        SELECT rv.*, f.name AS field_name, f.label AS field_label, f.field_type AS field_type, f.order_index
        FROM response_values rv
        JOIN fields f ON f.id = rv.field_id
        WHERE rv.submission_id = ANY(?)
        ORDER BY f.order_index ASC
        """,
        sub_ids,
    )

    file_rows = await db.fetch_all(
        """
        SELECT * FROM uploaded_files
        WHERE submission_id = ANY(?)
        """,
        sub_ids,
    )
    files_lookup: Dict[str, SimpleNamespace] = {}
    for fr in file_rows:
        f_ns = uploaded_file_from_row(fr)
        files_lookup[str(f_ns.id)] = f_ns
        files_lookup[f_ns.file_path] = f_ns
        files_lookup[f_ns.stored_name] = f_ns

    rv_by_sub: Dict[str, List[SubmissionFieldResponseItem]] = {}
    for rv in rv_rows:
        sid = str(rv["submission_id"])
        ftype = rv["field_type"]
        val_json = parse_json(rv.get("value_json"), None)
        val: Any = rv.get("value_text")
        if val_json is not None:
            val = val_json
        elif rv.get("value_number") is not None:
            num = float(rv["value_number"])
            val = int(num) if num.is_integer() else num

        file_id = None
        file_name = None
        file_size = None
        if ftype == "file_upload" and rv.get("value_text"):
            f_ns = files_lookup.get(str(rv["value_text"]))
            if f_ns:
                file_id = f_ns.id
                file_name = f_ns.original_name
                file_size = f_ns.file_size

        rv_by_sub.setdefault(sid, []).append(
            SubmissionFieldResponseItem(
                field_id=parse_uuid(rv["field_id"]),
                label=rv["field_label"],
                field_type=ftype,
                value=val,
                file_id=file_id,
                file_name=file_name,
                file_size=file_size,
            )
        )

    completion_times = [
        float(r["completion_time_seconds"])
        for r in sub_rows
        if r.get("completion_time_seconds") is not None
    ]
    avg_time = (
        round(sum(completion_times) / len(completion_times), 2)
        if completion_times
        else None
    )

    submissions_list: List[SubmissionDetailItem] = []
    for r in sub_rows:
        s_ns = submission_from_row(r)
        submissions_list.append(
            SubmissionDetailItem(
                submission_id=s_ns.id,
                response_id=s_ns.response_id or str(s_ns.id),
                version_id=s_ns.form_version_id,
                version_number=int(r["version_number"]),
                status=s_ns.status,
                is_archived=s_ns.is_archived,
                archived_at=s_ns.archived_at,
                started_at=s_ns.started_at,
                submitted_at=s_ns.submitted_at,
                completion_time_seconds=s_ns.completion_time_seconds,
                respondent_ip=s_ns.respondent_ip,
                responses=rv_by_sub.get(str(s_ns.id), []),
            )
        )

    return FormSubmissionsListResponse(
        form_id=form.id,
        form_title=form.title,
        total_submissions=len(submissions_list),
        average_completion_time_seconds=avg_time,
        submissions=submissions_list,
    )


form_service = SimpleNamespace(
    get_form_or_404=get_form_or_404,
    assert_form_owner=assert_form_owner,
    assert_form_owner_by_id=assert_form_owner_by_id,
    assert_field_owner=assert_field_owner,
    assert_rule_owner=assert_rule_owner,
    create_form=create_form,
    list_forms=list_forms,
    get_form_schema=get_form_schema,
    update_form=update_form,
    archive_form=archive_form,
    add_field=add_field,
    update_field=update_field,
    remove_field=remove_field,
    reorder_fields=reorder_fields,
    create_conditional_rule=create_conditional_rule,
    get_form_rules=get_form_rules,
    update_conditional_rule=update_conditional_rule,
    delete_conditional_rule=delete_conditional_rule,
    publish_form=publish_form,
    create_new_draft=create_new_draft,
    get_form_versions=get_form_versions,
    get_version_detail=get_version_detail,
    generate_shareable_link=generate_shareable_link,
    get_public_form_by_slug=get_public_form_by_slug,
    start_public_session=start_public_session,
    submit_public_response=submit_public_response,
    get_form_submissions=get_form_submissions,
)
