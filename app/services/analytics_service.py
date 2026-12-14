"""
Milestone 3 Analytics & Paginated Responses Service (Async Cloudflare D1).

Computes form-level KPIs, field-wise option/rating distributions, and
paginated, searchable, field-filterable submission listings.
"""
import json
import math
import uuid
from collections import Counter
from datetime import date, datetime, time, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status

from app.db.d1 import (
    D1Database,
    field_from_row,
    form_from_row,
    option_from_row,
    parse_dt,
    parse_json,
    parse_uuid,
    submission_from_row,
    to_bool,
    uploaded_file_from_row,
    version_from_row,
)
from app.schemas.analytics import (
    AnalyticsVersionOption,
    DistributionItem,
    FieldDistribution,
    FormAnalyticsResponse,
    PaginatedResponsesResponse,
    PaginatedSubmissionItem,
    ResponseFieldMeta,
)
from app.schemas.form import SubmissionFieldResponseItem
from app.services.form_service import get_form_or_404


def _assert_form_access(form: SimpleNamespace, current_user: Any) -> None:
    if current_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required to view analytics or responses for this form.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if getattr(current_user, "is_admin", False):
        return
    if form.owner_id is None or form.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view analytics or responses for this form.",
        )


def _normalize_date_bound(val: Any, end_of_day: bool = False) -> Optional[str]:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        dt = val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    if isinstance(val, date):
        t = time(23, 59, 59, 999999) if end_of_day else time(0, 0, 0, 0)
        return datetime.combine(val, t, tzinfo=timezone.utc).isoformat()

    raw = str(val).strip()
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        parsed_date = date.fromisoformat(raw)
        t = time(23, 59, 59, 999999) if end_of_day else time(0, 0, 0, 0)
        return datetime.combine(parsed_date, t, tzinfo=timezone.utc).isoformat()

    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if not dt.tzinfo:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _format_duration(seconds: float) -> str:
    if seconds <= 0:
        return "0s"
    if seconds < 60:
        return f"{round(seconds, 1)}s"
    mins = int(seconds // 60)
    secs = int(round(seconds % 60))
    return f"{mins}m {secs}s"


def _extract_rv_value(rv_row: Dict[str, Any]) -> Any:
    val_json = parse_json(rv_row.get("value_json"), None)
    if val_json is not None:
        return val_json
    if rv_row.get("value_number") is not None:
        num = float(rv_row["value_number"])
        return int(num) if num.is_integer() else num
    return rv_row.get("value_text")


async def _load_version_fields(
    db: D1Database, version_ids: List[str]
) -> Tuple[List[SimpleNamespace], Dict[str, SimpleNamespace]]:
    if not version_ids:
        return [], {}
    ids_json = json.dumps(version_ids)
    field_rows = await db.fetch_all(
        """
        SELECT * FROM fields
        WHERE form_version_id IN (SELECT value FROM json_each(?))
        ORDER BY order_index ASC, created_at ASC
        """,
        ids_json,
    )
    if not field_rows:
        return [], {}

    opt_rows = await db.fetch_all(
        """
        SELECT * FROM field_options
        WHERE field_id IN (
            SELECT id FROM fields WHERE form_version_id IN (SELECT value FROM json_each(?))
        )
        ORDER BY order_index ASC
        """,
        ids_json,
    )
    opts_by_field: Dict[str, List[SimpleNamespace]] = {}
    for orow in opt_rows:
        opts_by_field.setdefault(str(orow["field_id"]), []).append(option_from_row(orow))

    fields_list: List[SimpleNamespace] = []
    fields_by_id: Dict[str, SimpleNamespace] = {}
    for frow in field_rows:
        f_ns = field_from_row(frow, opts_by_field.get(str(frow["id"]), []))
        fields_list.append(f_ns)
        fields_by_id[str(f_ns.id)] = f_ns
    return fields_list, fields_by_id


async def get_form_analytics(
    db: D1Database,
    form_id: uuid.UUID,
    current_user: Any = None,
    from_date: Any = None,
    to_date: Any = None,
    version_id: Optional[uuid.UUID] = None,
) -> FormAnalyticsResponse:
    form = await get_form_or_404(db, form_id)
    _assert_form_access(form, current_user)

    ver_rows = await db.fetch_all(
        """
        SELECT * FROM form_versions
        WHERE form_id = ?
        ORDER BY version_number DESC
        """,
        str(form.id),
    )
    versions = [version_from_row(v) for v in ver_rows]
    version_options = [
        AnalyticsVersionOption(
            id=v.id,
            version_number=v.version_number,
            is_active=v.is_active,
            is_published=v.is_published,
        )
        for v in versions
    ]

    if version_id is not None:
        matched_v = next((v for v in versions if v.id == version_id), None)
        if not matched_v:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Version '{version_id}' not found for form '{form_id}'.",
            )
        target_version = matched_v
    else:
        target_version = next((v for v in versions if v.is_active), versions[0] if versions else None)

    clauses = ["fv.form_id = ?"]
    params: List[Any] = [str(form.id)]

    if version_id is not None:
        clauses.append("s.form_version_id = ?")
        params.append(str(version_id))

    from_iso = _normalize_date_bound(from_date, end_of_day=False)
    to_iso = _normalize_date_bound(to_date, end_of_day=True)
    if from_iso:
        clauses.append("COALESCE(s.submitted_at, s.started_at, s.created_at) >= ?")
        params.append(from_iso)
    if to_iso:
        clauses.append("COALESCE(s.submitted_at, s.started_at, s.created_at) <= ?")
        params.append(to_iso)

    where_sql = " AND ".join(clauses)
    sub_rows = await db.fetch_all(
        f"""
        SELECT s.*
        FROM submissions s
        JOIN form_versions fv ON fv.id = s.form_version_id
        WHERE {where_sql}
        """,
        *params,
    )

    submitted_rows = [r for r in sub_rows if r.get("status") == "submitted"]
    incomplete_rows = [r for r in sub_rows if r.get("status") == "in_progress"]
    total_submissions = len(submitted_rows)
    incomplete_submissions = len(incomplete_rows)
    started_submissions = total_submissions + incomplete_submissions
    completion_rate = (
        round((total_submissions / started_submissions) * 100.0, 2)
        if started_submissions > 0
        else 0.0
    )

    completion_times = [
        float(r["completion_time_seconds"])
        for r in submitted_rows
        if r.get("completion_time_seconds") is not None
    ]
    avg_sec = round(sum(completion_times) / len(completion_times), 2) if completion_times else 0.0
    avg_formatted = _format_duration(avg_sec)

    dist_types = {"dropdown", "radio", "multi_checkbox", "rating"}
    target_fields: List[SimpleNamespace] = []
    if target_version:
        all_fields, _ = await _load_version_fields(db, [str(target_version.id)])
        target_fields = [f for f in all_fields if f.field_type.lower() in dist_types]

    # Map every version's field IDs in this form back to matching field label/id on target_fields
    all_version_ids = [str(target_version.id)] if (version_id and target_version) else [str(v.id) for v in versions]
    all_form_fields, all_fields_by_id = await _load_version_fields(db, all_version_ids)
    target_by_label_type: Dict[Tuple[str, str], uuid.UUID] = {
        (f.label.strip().lower(), f.field_type.lower()): f.id for f in target_fields
    }

    rv_rows: List[Dict[str, Any]] = []
    if submitted_rows:
        submitted_ids = [str(r["id"]) for r in submitted_rows]
        rv_rows = await db.fetch_all(
            """
            SELECT rv.*
            FROM response_values rv
            WHERE rv.submission_id IN (SELECT value FROM json_each(?))
            """,
            json.dumps(submitted_ids),
        )

    values_by_target_field: Dict[uuid.UUID, List[Any]] = {f.id: [] for f in target_fields}
    for rv in rv_rows:
        fid_str = str(rv["field_id"])
        f_meta = all_fields_by_id.get(fid_str)
        if not f_meta or f_meta.field_type.lower() not in dist_types:
            continue
        target_fid = f_meta.id if f_meta.id in values_by_target_field else target_by_label_type.get(
            (f_meta.label.strip().lower(), f_meta.field_type.lower())
        )
        if target_fid is None:
            continue
        val = _extract_rv_value(rv)
        if val is not None and val != "" and val != []:
            values_by_target_field[target_fid].append(val)

    field_distributions: List[FieldDistribution] = []
    for f in target_fields:
        vals = values_by_target_field.get(f.id, [])
        ftype = f.field_type.lower()
        opt_label_map = {str(o.value): o.label for o in (f.options or [])}
        total_resp = len(vals)
        breakdown: List[DistributionItem] = []

        if ftype == "rating":
            counts: Counter = Counter()
            for v in vals:
                try:
                    score = int(float(v))
                    counts[score] += 1
                except (ValueError, TypeError):
                    pass
            for score in sorted(counts.keys(), reverse=True):
                cnt = counts[score]
                pct = round((cnt / total_resp) * 100.0, 2) if total_resp > 0 else 0.0
                breakdown.append(
                    DistributionItem(
                        label=f"{score} / 5",
                        value=str(score),
                        count=cnt,
                        percentage=pct,
                    )
                )
        elif ftype == "multi_checkbox":
            counts = Counter()
            for v in vals:
                items = v if isinstance(v, list) else [v]
                for item in items:
                    if item is not None and str(item) != "":
                        counts[str(item)] += 1
            for opt in f.options or []:
                cnt = counts.pop(str(opt.value), 0)
                if cnt > 0 or total_resp > 0:
                    pct = round((cnt / total_resp) * 100.0, 2) if total_resp > 0 else 0.0
                    breakdown.append(
                        DistributionItem(
                            label=opt.label,
                            value=opt.value,
                            count=cnt,
                            percentage=pct,
                        )
                    )
            for rem_val, cnt in counts.most_common():
                pct = round((cnt / total_resp) * 100.0, 2) if total_resp > 0 else 0.0
                breakdown.append(
                    DistributionItem(
                        label=opt_label_map.get(rem_val, rem_val),
                        value=rem_val,
                        count=cnt,
                        percentage=pct,
                    )
                )
        else:
            counts = Counter(str(v) for v in vals)
            for opt in f.options or []:
                cnt = counts.pop(str(opt.value), 0)
                if cnt > 0 or total_resp > 0:
                    pct = round((cnt / total_resp) * 100.0, 2) if total_resp > 0 else 0.0
                    breakdown.append(
                        DistributionItem(
                            label=opt.label,
                            value=opt.value,
                            count=cnt,
                            percentage=pct,
                        )
                    )
            for rem_val, cnt in counts.most_common():
                pct = round((cnt / total_resp) * 100.0, 2) if total_resp > 0 else 0.0
                breakdown.append(
                    DistributionItem(
                        label=opt_label_map.get(rem_val, rem_val),
                        value=rem_val,
                        count=cnt,
                        percentage=pct,
                    )
                )

        field_distributions.append(
            FieldDistribution(
                field_id=f.id,
                label=f.label,
                field_type=f.field_type,
                total_responses=total_resp,
                breakdown=breakdown,
            )
        )

    return FormAnalyticsResponse(
        form_id=form.id,
        form_title=form.title,
        total_submissions=total_submissions,
        started_submissions=started_submissions,
        incomplete_submissions=incomplete_submissions,
        completion_rate=completion_rate,
        average_completion_time_seconds=avg_sec,
        average_completion_time=avg_formatted,
        field_distributions=field_distributions,
        versions=version_options,
    )


async def get_paginated_responses(
    db: D1Database,
    form_id: uuid.UUID,
    current_user: Any = None,
    page: int = 1,
    page_size: int = 20,
    from_date: Any = None,
    to_date: Any = None,
    status_filter: str = "all",
    field_id: Optional[uuid.UUID] = None,
    field_value: Optional[str] = None,
    search: Optional[str] = None,
    include_archived: bool = False,
) -> PaginatedResponsesResponse:
    form = await get_form_or_404(db, form_id)
    _assert_form_access(form, current_user)

    ver_rows = await db.fetch_all(
        "SELECT * FROM form_versions WHERE form_id = ? ORDER BY version_number DESC",
        str(form.id),
    )
    versions = [version_from_row(v) for v in ver_rows]
    active_version = next((v for v in versions if v.is_active), versions[0] if versions else None)

    active_fields: List[SimpleNamespace] = []
    if active_version:
        active_fields, _ = await _load_version_fields(db, [str(active_version.id)])

    fields_meta = [
        ResponseFieldMeta(
            field_id=f.id,
            label=f.label,
            field_type=f.field_type,
            options=[o.label for o in (f.options or [])],
        )
        for f in active_fields
    ]

    clauses = ["fv.form_id = ?"]
    params: List[Any] = [str(form.id)]

    clean_status = (status_filter or "all").strip().lower()
    if clean_status == "archived":
        clauses.append("s.is_archived = 1")
    else:
        if not include_archived:
            clauses.append("s.is_archived = 0")
        if clean_status in ("completed", "submitted"):
            clauses.append("s.status = 'submitted'")
        elif clean_status in ("incomplete", "in_progress"):
            clauses.append("s.status = 'in_progress'")

    from_iso = _normalize_date_bound(from_date, end_of_day=False)
    to_iso = _normalize_date_bound(to_date, end_of_day=True)
    if from_iso:
        clauses.append("COALESCE(s.submitted_at, s.started_at, s.created_at) >= ?")
        params.append(from_iso)
    if to_iso:
        clauses.append("COALESCE(s.submitted_at, s.started_at, s.created_at) <= ?")
        params.append(to_iso)

    where_sql = " AND ".join(clauses)
    sub_rows = await db.fetch_all(
        f"""
        SELECT s.*, fv.version_number
        FROM submissions s
        JOIN form_versions fv ON fv.id = s.form_version_id
        WHERE {where_sql}
        ORDER BY COALESCE(s.submitted_at, s.started_at, s.created_at) DESC
        """,
        *params,
    )

    if not sub_rows:
        return PaginatedResponsesResponse(
            form_id=form.id,
            form_title=form.title,
            retention_days=form.retention_days,
            items=[],
            total=0,
            page=page,
            page_size=page_size,
            total_pages=1,
            fields=fields_meta,
        )

    sub_ids = [str(r["id"]) for r in sub_rows]
    rv_rows = await db.fetch_all(
        """
        SELECT rv.*, f.label AS field_label, f.field_type AS field_type, f.order_index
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

    # Preload options for all fields across versions so option labels match field_value filter too
    all_version_ids = [str(v.id) for v in versions]
    _, all_fields_by_id = await _load_version_fields(db, all_version_ids)

    rv_by_sub: Dict[str, List[Dict[str, Any]]] = {}
    for rv in rv_rows:
        rv_by_sub.setdefault(str(rv["submission_id"]), []).append(rv)

    filter_fid_str = str(field_id) if field_id else None
    filter_fval_clean = field_value.strip().lower() if field_value is not None and field_value.strip() != "" else None
    filter_target_label = None
    if filter_fid_str and filter_fid_str in all_fields_by_id:
        filter_target_label = all_fields_by_id[filter_fid_str].label.strip().lower()

    search_clean = search.strip().lower() if search and search.strip() else None

    filtered_sub_rows: List[Dict[str, Any]] = []
    for s_row in sub_rows:
        sid = str(s_row["id"])
        sub_rvs = rv_by_sub.get(sid, [])

        if filter_fid_str and filter_fval_clean is not None:
            matched_fv = False
            for rv in sub_rvs:
                rv_fid = str(rv["field_id"])
                rv_label = (rv.get("field_label") or "").strip().lower()
                if rv_fid != filter_fid_str and (
                    filter_target_label is None or rv_label != filter_target_label
                ):
                    continue
                val = _extract_rv_value(rv)
                f_obj = all_fields_by_id.get(rv_fid)
                val_to_label = (
                    {str(o.value).strip().lower(): o.label.strip().lower() for o in (f_obj.options or [])}
                    if f_obj
                    else {}
                )
                candidates = val if isinstance(val, list) else [val]
                for c in candidates:
                    if c is None:
                        continue
                    c_str = str(c).strip().lower()
                    if c_str == filter_fval_clean or val_to_label.get(c_str) == filter_fval_clean:
                        matched_fv = True
                        break
                if matched_fv:
                    break
            if not matched_fv:
                continue

        if search_clean:
            haystack_parts = [
                str(s_row.get("response_id") or ""),
                str(s_row.get("respondent_ip") or ""),
                str(s_row.get("status") or ""),
            ]
            for rv in sub_rvs:
                val = _extract_rv_value(rv)
                if isinstance(val, list):
                    haystack_parts.extend(str(x) for x in val)
                elif val is not None:
                    haystack_parts.append(str(val))
            if search_clean not in " ".join(haystack_parts).lower():
                continue

        filtered_sub_rows.append(s_row)

    total = len(filtered_sub_rows)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    offset = max(0, (page - 1) * page_size)
    page_rows = filtered_sub_rows[offset : offset + page_size]

    items: List[PaginatedSubmissionItem] = []
    for s_row in page_rows:
        s_ns = submission_from_row(s_row)
        sid = str(s_ns.id)
        sub_rvs = rv_by_sub.get(sid, [])
        responses_list: List[SubmissionFieldResponseItem] = []
        answers_dict: Dict[str, Any] = {}

        for rv in sub_rvs:
            val = _extract_rv_value(rv)
            ftype = rv["field_type"]
            file_id = None
            file_name = None
            file_size = None
            if ftype == "file_upload" and rv.get("value_text"):
                f_ns = files_lookup.get(str(rv["value_text"]))
                if f_ns:
                    file_id = f_ns.id
                    file_name = f_ns.original_name
                    file_size = f_ns.file_size

            responses_list.append(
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
            answers_dict[rv["field_label"]] = val

        items.append(
            PaginatedSubmissionItem(
                id=s_ns.id,
                submission_id=s_ns.id,
                response_id=s_ns.response_id or str(s_ns.id),
                version_id=s_ns.form_version_id,
                version_number=int(s_row["version_number"]),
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
        )

    return PaginatedResponsesResponse(
        form_id=form.id,
        form_title=form.title,
        retention_days=form.retention_days,
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        fields=fields_meta,
    )


analytics_service = SimpleNamespace(
    get_form_analytics=get_form_analytics,
    get_paginated_responses=get_paginated_responses,
)
