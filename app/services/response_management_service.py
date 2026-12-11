"""
Milestone 3 Task 3: Export, Detail Inspection, Bulk Delete & Retention Service (D1).
"""
import csv
import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status

from app.db.d1 import (
    D1Database,
    form_from_row,
    parse_uuid,
    submission_from_row,
    uploaded_file_from_row,
    utcnow_iso,
)
from app.schemas.analytics import (
    BulkDeleteResponsesResult,
    ResponseDetailResponse,
    RetentionApplyResult,
    RetentionPolicyResponse,
)
from app.schemas.form import SubmissionFieldResponseItem
from app.services.analytics_service import _assert_form_access, _extract_rv_value
from app.services.form_service import get_form_or_404


def _apply_status_clause(
    clauses: List[str], status_filter: str, include_archived: bool
) -> None:
    clean = (status_filter or "completed").strip().lower()
    if clean == "archived":
        clauses.append("s.is_archived = 1")
    else:
        if not include_archived:
            clauses.append("s.is_archived = 0")
        if clean in ("completed", "submitted"):
            clauses.append("s.status = 'submitted'")
        elif clean in ("incomplete", "in_progress"):
            clauses.append("s.status = 'in_progress'")


async def _load_export_dataset(
    db: D1Database,
    form_id: uuid.UUID,
    current_user: Any,
    version_id: Optional[uuid.UUID] = None,
    include_archived: bool = False,
    status_filter: str = "completed",
) -> Tuple[Any, List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, List[Dict[str, Any]]], Dict[str, Any]]:
    form = await get_form_or_404(db, form_id)
    _assert_form_access(form, current_user)

    ver_rows = await db.fetch_all(
        "SELECT * FROM form_versions WHERE form_id = ? ORDER BY version_number DESC",
        str(form.id),
    )
    if version_id is not None:
        target_v = next((v for v in ver_rows if str(v["id"]) == str(version_id)), None)
        if not target_v:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Version '{version_id}' not found for form '{form_id}'.",
            )
    else:
        target_v = next((v for v in ver_rows if v.get("is_active")), ver_rows[0] if ver_rows else None)

    header_fields: List[Dict[str, Any]] = []
    if target_v:
        header_fields = await db.fetch_all(
            "SELECT * FROM fields WHERE form_version_id = ? ORDER BY order_index ASC, created_at ASC",
            str(target_v["id"]),
        )

    clauses = ["fv.form_id = ?"]
    params: List[Any] = [str(form.id)]
    if version_id is not None:
        clauses.append("s.form_version_id = ?")
        params.append(str(version_id))
    _apply_status_clause(clauses, status_filter, include_archived)

    sub_rows = await db.fetch_all(
        f"""
        SELECT s.*, fv.version_number
        FROM submissions s
        JOIN form_versions fv ON fv.id = s.form_version_id
        WHERE {" AND ".join(clauses)}
        ORDER BY COALESCE(s.submitted_at, s.started_at, s.created_at) DESC
        """,
        *params,
    )

    if not sub_rows:
        return form, header_fields, [], {}, {}

    sub_ids = [str(r["id"]) for r in sub_rows]
    rv_rows = await db.fetch_all(
        """
        SELECT rv.*, f.label AS field_label, f.name AS field_name, f.field_type AS field_type, f.order_index
        FROM response_values rv
        JOIN fields f ON f.id = rv.field_id
        WHERE rv.submission_id IN (SELECT value FROM json_each(?))
        ORDER BY f.order_index ASC
        """,
        json.dumps(sub_ids),
    )
    file_rows = await db.fetch_all(
        """
        SELECT * FROM uploaded_files
        WHERE submission_id IN (SELECT value FROM json_each(?))
        """,
        json.dumps(sub_ids),
    )
    files_lookup: Dict[str, Any] = {}
    for fr in file_rows:
        f_ns = uploaded_file_from_row(fr)
        files_lookup[str(f_ns.id)] = f_ns
        files_lookup[f_ns.file_path] = f_ns
        files_lookup[f_ns.stored_name] = f_ns

    rv_by_sub: Dict[str, List[Dict[str, Any]]] = {}
    for rv in rv_rows:
        rv_by_sub.setdefault(str(rv["submission_id"]), []).append(rv)

    return form, header_fields, sub_rows, rv_by_sub, files_lookup


async def export_csv(
    db: D1Database,
    form_id: uuid.UUID,
    current_user: Any,
    version_id: Optional[uuid.UUID] = None,
    include_archived: bool = False,
    status_filter: str = "completed",
) -> str:
    form, header_fields, sub_rows, rv_by_sub, files_by_id = await _load_export_dataset(
        db, form_id, current_user, version_id, include_archived, status_filter
    )

    seen_labels = {f["label"] for f in header_fields}
    ordered_labels = [f["label"] for f in header_fields]
    for rvs in rv_by_sub.values():
        for rv in rvs:
            lbl = rv["field_label"]
            if lbl not in seen_labels:
                seen_labels.add(lbl)
                ordered_labels.append(lbl)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Response ID",
            "Submitted At",
            *ordered_labels,
        ]
    )

    for s_row in sub_rows:
        s_ns = submission_from_row(s_row)
        label_values: Dict[str, str] = {}
        for rv in rv_by_sub.get(str(s_ns.id), []):
            val = _extract_rv_value(rv)
            if rv["field_type"] == "file_upload" and rv.get("value_text"):
                f_ns = files_by_id.get(str(rv["value_text"]))
                val = f_ns.original_name if f_ns else rv["value_text"]
            elif isinstance(val, list):
                val = ", ".join(str(x) for x in val)
            label_values[rv["field_label"]] = "" if val is None else str(val)

        writer.writerow(
            [
                s_ns.response_id or str(s_ns.id),
                s_ns.submitted_at.isoformat() if s_ns.submitted_at else "",
                *[label_values.get(lbl, "") for lbl in ordered_labels],
            ]
        )

    return output.getvalue()


async def export_json(
    db: D1Database,
    form_id: uuid.UUID,
    current_user: Any,
    version_id: Optional[uuid.UUID] = None,
    include_archived: bool = False,
    status_filter: str = "completed",
) -> str:
    form, _, sub_rows, rv_by_sub, files_by_id = await _load_export_dataset(
        db, form_id, current_user, version_id, include_archived, status_filter
    )

    exported_items: List[Dict[str, Any]] = []
    for s_row in sub_rows:
        s_ns = submission_from_row(s_row)
        item_dict: Dict[str, Any] = {
            "response_id": s_ns.response_id or str(s_ns.id),
            "submission_id": str(s_ns.id),
            "version_number": int(s_row["version_number"]),
            "status": s_ns.status,
            "submitted_at": s_ns.submitted_at.isoformat() if s_ns.submitted_at else None,
        }
        for rv in rv_by_sub.get(str(s_ns.id), []):
            val = _extract_rv_value(rv)
            if rv["field_type"] == "file_upload" and rv.get("value_text"):
                f_ns = files_by_id.get(str(rv["value_text"]))
                if f_ns:
                    val = f_ns.original_name
            item_dict[rv["field_label"]] = val

        exported_items.append(item_dict)

    return json.dumps(exported_items, indent=2, default=str)


async def get_response_detail(
    db: D1Database, response_identifier: str, current_user: Any
) -> ResponseDetailResponse:
    row = await db.fetch_one(
        """
        SELECT s.*, fv.version_number, fv.form_id AS parent_form_id,
               f.title AS parent_form_title, f.owner_id AS parent_owner_id,
               f.status AS parent_form_status, f.is_active AS parent_form_is_active,
               f.retention_days AS parent_retention_days,
               f.created_at AS parent_created_at, f.updated_at AS parent_updated_at
        FROM submissions s
        JOIN form_versions fv ON fv.id = s.form_version_id
        JOIN forms f ON f.id = fv.form_id
        WHERE s.id = ? OR s.response_id = ?
        LIMIT 1
        """,
        str(response_identifier),
        str(response_identifier),
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Response '{response_identifier}' not found.",
        )

    form_ns = form_from_row(
        {
            "id": row["parent_form_id"],
            "title": row["parent_form_title"],
            "owner_id": row.get("parent_owner_id"),
            "status": row["parent_form_status"],
            "is_active": row.get("parent_form_is_active", 1),
            "retention_days": row.get("parent_retention_days", 90),
            "created_at": row["parent_created_at"],
            "updated_at": row["parent_updated_at"],
        }
    )
    _assert_form_access(form_ns, current_user)

    s_ns = submission_from_row(row)
    rv_rows = await db.fetch_all(
        """
        SELECT rv.*, f.label AS field_label, f.field_type AS field_type, f.order_index
        FROM response_values rv
        JOIN fields f ON f.id = rv.field_id
        WHERE rv.submission_id = ?
        ORDER BY f.order_index ASC
        """,
        str(s_ns.id),
    )
    file_rows = await db.fetch_all(
        "SELECT * FROM uploaded_files WHERE submission_id = ?",
        str(s_ns.id),
    )
    files_lookup: Dict[str, Any] = {}
    for fr in file_rows:
        f_ns = uploaded_file_from_row(fr)
        files_lookup[str(f_ns.id)] = f_ns
        files_lookup[f_ns.file_path] = f_ns
        files_lookup[f_ns.stored_name] = f_ns

    responses_list: List[SubmissionFieldResponseItem] = []
    answers_dict: Dict[str, Any] = {}
    for rv in rv_rows:
        val = _extract_rv_value(rv)
        file_id = None
        file_name = None
        file_size = None
        if rv["field_type"] == "file_upload" and rv.get("value_text"):
            f_ns = files_lookup.get(str(rv["value_text"]))
            if f_ns:
                file_id = f_ns.id
                file_name = f_ns.original_name
                file_size = f_ns.file_size

        responses_list.append(
            SubmissionFieldResponseItem(
                field_id=parse_uuid(rv["field_id"]),
                label=rv["field_label"],
                field_type=rv["field_type"],
                value=val,
                file_id=file_id,
                file_name=file_name,
                file_size=file_size,
            )
        )
        answers_dict[rv["field_label"]] = val

    return ResponseDetailResponse(
        id=s_ns.id,
        submission_id=s_ns.id,
        form_id=form_ns.id,
        form_title=form_ns.title,
        response_id=s_ns.response_id or str(s_ns.id),
        version_id=s_ns.form_version_id,
        version_number=int(row["version_number"]),
        status=s_ns.status,
        is_archived=s_ns.is_archived,
        archived_at=s_ns.archived_at,
        started_at=s_ns.started_at,
        submitted_at=s_ns.submitted_at,
        completion_time_seconds=s_ns.completion_time_seconds,
        respondent_ip=s_ns.respondent_ip,
        responses=responses_list,
        answers=answers_dict,
    )


async def bulk_delete_responses(
    db: D1Database,
    response_ids: List[uuid.UUID],
    current_user: Any,
    form_id: Optional[uuid.UUID] = None,
) -> BulkDeleteResponsesResult:
    if not response_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No response IDs supplied for deletion.",
        )

    if form_id is not None:
        form = await get_form_or_404(db, form_id)
        _assert_form_access(form, current_user)

    target_strs = [str(rid) for rid in response_ids]
    rows = await db.fetch_all(
        """
        SELECT s.id, fv.form_id, f.owner_id
        FROM submissions s
        JOIN form_versions fv ON fv.id = s.form_version_id
        JOIN forms f ON f.id = fv.form_id
        WHERE s.id IN (SELECT value FROM json_each(?))
        """,
        json.dumps(target_strs),
    )

    if form_id is not None:
        rows = [r for r in rows if str(r["form_id"]) == str(form_id)]

    for r in rows:
        owner_uuid = parse_uuid(r.get("owner_id"))
        if (
            current_user is not None
            and owner_uuid is not None
            and owner_uuid != current_user.id
            and not getattr(current_user, "is_admin", False)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to delete one or more selected responses.",
            )

    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No matching responses found for deletion.",
        )

    deleted_id_strs = [str(r["id"]) for r in rows]
    deleted_uuids = [uuid.UUID(sid) for sid in deleted_id_strs]
    ids_json = json.dumps(deleted_id_strs)
    resolved_form_id = str(form_id) if form_id else str(rows[0]["form_id"])
    audit_id = str(uuid.uuid4())
    now = utcnow_iso()

    await db.batch(
        [
            (
                "UPDATE uploaded_files SET submission_id = NULL, updated_at = ? WHERE submission_id IN (SELECT value FROM json_each(?))",
                (now, ids_json),
            ),
            (
                "DELETE FROM response_values WHERE submission_id IN (SELECT value FROM json_each(?))",
                (ids_json,),
            ),
            (
                "DELETE FROM submissions WHERE id IN (SELECT value FROM json_each(?))",
                (ids_json,),
            ),
            (
                """
                INSERT INTO audit_logs (
                    id, user_id, form_id, action, target_ids, details, created_at, updated_at
                ) VALUES (?, ?, ?, 'bulk_delete_responses', ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    str(current_user.id) if current_user else None,
                    resolved_form_id,
                    ids_json,
                    f"Bulk deleted {len(deleted_uuids)} response(s).",
                    now,
                    now,
                ),
            ),
        ]
    )

    return BulkDeleteResponsesResult(
        deleted_count=len(deleted_uuids),
        deleted_ids=deleted_uuids,
        audit_log_id=uuid.UUID(audit_id),
        message=f"Successfully deleted {len(deleted_uuids)} response(s).",
    )


async def update_retention_policy(
    db: D1Database,
    form_id: uuid.UUID,
    retention_days: int,
    current_user: Any,
) -> RetentionPolicyResponse:
    form = await get_form_or_404(db, form_id)
    _assert_form_access(form, current_user)

    now = utcnow_iso()
    await db.execute(
        "UPDATE forms SET retention_days = ?, updated_at = ? WHERE id = ?",
        retention_days,
        now,
        str(form.id),
    )

    return RetentionPolicyResponse(
        form_id=form.id,
        retention_days=retention_days,
        message=f"Retention policy updated to {retention_days} days.",
    )


async def apply_retention_policy(
    db: D1Database,
    form_id: uuid.UUID,
    current_user: Any,
    override_days: Optional[int] = None,
) -> RetentionApplyResult:
    form = await get_form_or_404(db, form_id)
    _assert_form_access(form, current_user)

    effective_days = override_days if override_days is not None else (form.retention_days or 90)
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=effective_days)).isoformat()

    stale_rows = await db.fetch_all(
        """
        SELECT s.id
        FROM submissions s
        JOIN form_versions fv ON fv.id = s.form_version_id
        WHERE fv.form_id = ?
          AND s.is_archived = 0
          AND COALESCE(s.submitted_at, s.created_at) <= ?
        """,
        str(form.id),
        cutoff_iso,
    )

    archived_id_strs = [str(r["id"]) for r in stale_rows]
    archived_uuids = [uuid.UUID(sid) for sid in archived_id_strs]
    audit_uuid: Optional[uuid.UUID] = None

    if archived_id_strs:
        ids_json = json.dumps(archived_id_strs)
        audit_id = str(uuid.uuid4())
        audit_uuid = uuid.UUID(audit_id)
        now = utcnow_iso()
        await db.batch(
            [
                (
                    """
                    UPDATE submissions
                    SET is_archived = 1, archived_at = ?, updated_at = ?
                    WHERE id IN (SELECT value FROM json_each(?))
                    """,
                    (now, now, ids_json),
                ),
                (
                    """
                    INSERT INTO audit_logs (
                        id, user_id, form_id, action, target_ids, details, created_at, updated_at
                    ) VALUES (?, ?, ?, 'apply_retention_policy', ?, ?, ?, ?)
                    """,
                    (
                        audit_id,
                        str(current_user.id) if current_user else None,
                        str(form.id),
                        ids_json,
                        f"Auto-archived {len(archived_uuids)} response(s) older than {effective_days} days.",
                        now,
                        now,
                    ),
                ),
            ]
        )

    return RetentionApplyResult(
        form_id=form.id,
        retention_days=effective_days,
        archived_count=len(archived_uuids),
        archived_ids=archived_uuids,
        audit_log_id=audit_uuid,
        message=f"Archived {len(archived_uuids)} response(s) older than {effective_days} days.",
    )


response_management_service = SimpleNamespace(
    export_csv=export_csv,
    export_json=export_json,
    get_response_detail=get_response_detail,
    bulk_delete_responses=bulk_delete_responses,
    update_retention_policy=update_retention_policy,
    apply_retention_policy=apply_retention_policy,
)
