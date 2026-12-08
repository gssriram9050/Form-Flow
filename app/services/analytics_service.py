"""
Milestone 3 Analytics & Paginated Responses Service.

Provides aggregation metrics, completion rates, field-wise distributions,
multi-criteria filtering, keyword search, and paginated response retrieval.
"""
import math
import uuid
from collections import defaultdict
from datetime import datetime, date, time, timezone
from decimal import Decimal
from typing import Optional, List, Dict, Any, Tuple

from fastapi import HTTPException, status
from sqlalchemy import select, func, and_, or_, cast, String
from sqlalchemy.orm import Session, selectinload

from app.models.form import Form
from app.models.form_version import FormVersion
from app.models.field import Field
from app.models.submission import Submission
from app.models.response_value import ResponseValue
from app.models.uploaded_file import UploadedFile
from app.schemas.form import SubmissionFieldResponseItem
from app.schemas.analytics import (
    DistributionItem,
    FieldDistribution,
    AnalyticsVersionOption,
    FormAnalyticsResponse,
    ResponseFieldMeta,
    PaginatedSubmissionItem,
    PaginatedResponsesResponse,
)


INCOMPLETE_STATUSES = ("incomplete", "started", "in_progress")
ANALYTICS_FIELD_TYPES = ("dropdown", "radio", "multi_checkbox", "rating")


class AnalyticsService:
    """Business logic for Milestone 3 analytics dashboards and filtered response exploration."""

    @staticmethod
    def _authorize_form_access(
        db: Session,
        form_id: uuid.UUID,
        current_user: Optional[Any] = None
    ) -> Form:
        """Fetch form and enforce owner authorization when form has an owner."""
        form = db.get(Form, form_id)
        if not form:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Form with ID '{form_id}' not found."
            )

        if form.created_by is not None:
            if not current_user:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required to view analytics or responses for this form."
                )
            if form.created_by != current_user.id and not getattr(current_user, "is_superuser", False):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to access analytics or responses for this form."
                )
        return form

    @staticmethod
    def _parse_date_range(
        from_date: Optional[str],
        to_date: Optional[str]
    ) -> Tuple[Optional[datetime], Optional[datetime]]:
        """Parse optional YYYY-MM-DD bounds into UTC start/end datetimes."""
        from_dt: Optional[datetime] = None
        to_dt: Optional[datetime] = None

        if from_date and from_date.strip():
            try:
                d_from = date.fromisoformat(from_date.strip()[:10])
                from_dt = datetime.combine(d_from, time.min, tzinfo=timezone.utc)
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Invalid 'from_date' format. Expected YYYY-MM-DD."
                )

        if to_date and to_date.strip():
            try:
                d_to = date.fromisoformat(to_date.strip()[:10])
                to_dt = datetime.combine(d_to, time.max, tzinfo=timezone.utc)
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Invalid 'to_date' format. Expected YYYY-MM-DD."
                )

        return from_dt, to_dt

    @staticmethod
    def _format_duration(seconds_float: float) -> str:
        """Format completion time in seconds into human-readable string (e.g. '4m 20s')."""
        total_secs = max(0, int(round(seconds_float)))
        if total_secs == 0:
            return "0s"
        mins, secs = divmod(total_secs, 60)
        hours, mins = divmod(mins, 60)
        if hours > 0:
            return f"{hours}h {mins}m {secs}s"
        if mins > 0:
            return f"{mins}m {secs}s"
        return f"{secs}s"

    def get_form_analytics(
        self,
        db: Session,
        form_id: uuid.UUID,
        current_user: Optional[Any] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        version_id: Optional[uuid.UUID] = None
    ) -> FormAnalyticsResponse:
        """
        Compute aggregated metrics (total submissions, started count, completion rate %,
        average completion time) and dropdown/rating field-wise distributions.
        """
        form = self._authorize_form_access(db, form_id, current_user)
        from_dt, to_dt = self._parse_date_range(from_date, to_date)

        versions = list(
            db.execute(
                select(FormVersion)
                .where(FormVersion.form_id == form.id)
                .order_by(FormVersion.version_number.desc())
            ).scalars().all()
        )
        version_ids = [v.id for v in versions]

        if version_id is not None:
            if version_id not in version_ids:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Form version '{version_id}' not found on this form."
                )
            target_version_ids = [version_id]
        else:
            target_version_ids = version_ids

        version_options = [
            AnalyticsVersionOption(
                id=v.id,
                version_number=v.version_number,
                is_active=v.is_active,
                is_published=v.is_published
            )
            for v in versions
        ]

        if not target_version_ids:
            return FormAnalyticsResponse(
                form_id=form.id,
                form_title=form.title,
                total_submissions=0,
                started_submissions=0,
                incomplete_submissions=0,
                completion_rate=0.0,
                average_completion_time_seconds=0.0,
                average_completion_time="0s",
                field_distributions=[],
                versions=version_options
            )

        # Query matching submissions using coalesced timestamp for date filters
        effective_ts = func.coalesce(Submission.submitted_at, Submission.started_at, Submission.created_at)
        filters = [Submission.form_version_id.in_(target_version_ids)]
        if from_dt is not None:
            filters.append(effective_ts >= from_dt)
        if to_dt is not None:
            filters.append(effective_ts <= to_dt)

        subs = list(db.execute(select(Submission).where(and_(*filters))).scalars().all())

        completed_subs = [s for s in subs if s.status == "submitted"]
        started_subs = [
            s for s in subs
            if s.status == "submitted" or s.status in INCOMPLETE_STATUSES
        ]

        total_submissions = len(completed_subs)
        started_submissions = len(started_subs)
        incomplete_submissions = max(0, started_submissions - total_submissions)
        completion_rate = (
            round((total_submissions / started_submissions) * 100.0, 1)
            if started_submissions > 0
            else 0.0
        )

        durations = [
            s.completion_time_seconds
            for s in completed_subs
            if s.completion_time_seconds is not None
        ]
        avg_seconds = round(sum(durations) / len(durations), 1) if durations else 0.0
        avg_formatted = self._format_duration(avg_seconds)

        # Load fields in target versions
        fields = list(
            db.execute(
                select(Field)
                .where(Field.form_version_id.in_(target_version_ids))
                .options(selectinload(Field.options))
                .order_by(Field.order_index.asc())
            ).scalars().all()
        )

        # Group analytics fields by (label, field_type) so cross-version aggregation works cleanly
        # Prioritize active/latest version metadata (versions are ordered desc)
        version_rank = {v.id: idx for idx, v in enumerate(versions)}
        sorted_fields = sorted(
            fields,
            key=lambda f: (version_rank.get(f.form_version_id, 999), f.order_index)
        )

        grouped_fields: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for f in sorted_fields:
            ftype = f.field_type.lower()
            if ftype not in ANALYTICS_FIELD_TYPES:
                continue
            key = (f.label.strip(), ftype)
            if key not in grouped_fields:
                grouped_fields[key] = {
                    "rep_field": f,
                    "field_ids": [],
                    "option_lookup": {},
                    "ordered_labels": []
                }
            grp = grouped_fields[key]
            grp["field_ids"].append(f.id)
            for opt in sorted(f.options, key=lambda o: o.order_index):
                lbl = opt.label.strip()
                val = opt.value.strip()
                if lbl not in grp["ordered_labels"]:
                    grp["ordered_labels"].append(lbl)
                grp["option_lookup"][val.lower()] = lbl
                grp["option_lookup"][lbl.lower()] = lbl

        # Fetch all ResponseValues for completed submissions in one query
        completed_ids = [s.id for s in completed_subs]
        all_target_field_ids = [
            fid
            for grp in grouped_fields.values()
            for fid in grp["field_ids"]
        ]

        rv_by_field_id: Dict[uuid.UUID, List[ResponseValue]] = defaultdict(list)
        if completed_ids and all_target_field_ids:
            rvs = list(
                db.execute(
                    select(ResponseValue).where(
                        and_(
                            ResponseValue.submission_id.in_(completed_ids),
                            ResponseValue.field_id.in_(all_target_field_ids)
                        )
                    )
                ).scalars().all()
            )
            for rv in rvs:
                rv_by_field_id[rv.field_id].append(rv)

        field_distributions: List[FieldDistribution] = []
        # Re-order groups by representative field's order_index
        ordered_groups = sorted(
            grouped_fields.values(),
            key=lambda g: g["rep_field"].order_index
        )

        for grp in ordered_groups:
            rep = grp["rep_field"]
            ftype = rep.field_type.lower()
            matching_rvs: List[ResponseValue] = []
            for fid in grp["field_ids"]:
                matching_rvs.extend(rv_by_field_id.get(fid, []))

            if ftype == "rating":
                counts = {str(star): 0 for star in range(1, 6)}
                total_resp = 0
                for rv in matching_rvs:
                    raw_num = rv.value_number if rv.value_number is not None else rv.value_text
                    if raw_num is None:
                        continue
                    try:
                        rating_int = int(round(float(raw_num)))
                        if 1 <= rating_int <= 5:
                            counts[str(rating_int)] += 1
                            total_resp += 1
                    except (ValueError, TypeError):
                        continue

                breakdown = []
                for star in range(5, 0, -1):
                    cnt = counts[str(star)]
                    pct = round((cnt / total_resp) * 100.0, 1) if total_resp > 0 else 0.0
                    breakdown.append(
                        DistributionItem(
                            label=f"{star} ★",
                            value=str(star),
                            count=cnt,
                            percentage=pct
                        )
                    )
                field_distributions.append(
                    FieldDistribution(
                        field_id=rep.id,
                        label=rep.label,
                        field_type=ftype,
                        total_responses=total_resp,
                        breakdown=breakdown
                    )
                )
            else:
                # Dropdown, Radio, Multi-checkbox
                counts: Dict[str, int] = {lbl: 0 for lbl in grp["ordered_labels"]}
                answered_submissions = set()
                total_selections = 0

                for rv in matching_rvs:
                    items: List[str] = []
                    if rv.value_json is not None and isinstance(rv.value_json, list):
                        items = [str(x).strip() for x in rv.value_json if str(x).strip()]
                    elif rv.value_text is not None and rv.value_text.strip():
                        items = [rv.value_text.strip()]
                    elif rv.value_number is not None:
                        items = [str(rv.value_number)]

                    if items:
                        answered_submissions.add(rv.submission_id)

                    for raw_item in items:
                        canonical_label = grp["option_lookup"].get(raw_item.lower(), raw_item)
                        if canonical_label not in counts:
                            counts[canonical_label] = 0
                        counts[canonical_label] += 1
                        total_selections += 1

                denom = len(answered_submissions) if ftype == "multi_checkbox" else total_selections
                breakdown = []
                for lbl, cnt in counts.items():
                    pct = round((cnt / denom) * 100.0, 1) if denom > 0 else 0.0
                    breakdown.append(
                        DistributionItem(
                            label=lbl,
                            value=lbl,
                            count=cnt,
                            percentage=pct
                        )
                    )
                field_distributions.append(
                    FieldDistribution(
                        field_id=rep.id,
                        label=rep.label,
                        field_type=ftype,
                        total_responses=len(answered_submissions),
                        breakdown=breakdown
                    )
                )

        return FormAnalyticsResponse(
            form_id=form.id,
            form_title=form.title,
            total_submissions=total_submissions,
            started_submissions=started_submissions,
            incomplete_submissions=incomplete_submissions,
            completion_rate=completion_rate,
            average_completion_time_seconds=avg_seconds,
            average_completion_time=avg_formatted,
            field_distributions=field_distributions,
            versions=version_options
        )

    def get_paginated_responses(
        self,
        db: Session,
        form_id: uuid.UUID,
        current_user: Optional[Any] = None,
        page: int = 1,
        page_size: int = 20,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        status_filter: Optional[str] = "all",
        field_id: Optional[uuid.UUID] = None,
        field_value: Optional[str] = None,
        search: Optional[str] = None,
        include_archived: bool = False
    ) -> PaginatedResponsesResponse:
        """
        Retrieve paginated, filtered, and keyword-searched form submissions.
        Supports filtering by date range, completion status, field_id + field_value, and search.
        """
        form = self._authorize_form_access(db, form_id, current_user)
        from_dt, to_dt = self._parse_date_range(from_date, to_date)

        versions = list(
            db.execute(
                select(FormVersion)
                .where(FormVersion.form_id == form.id)
                .order_by(FormVersion.version_number.desc())
            ).scalars().all()
        )
        version_map = {v.id: v for v in versions}
        version_ids = [v.id for v in versions]

        if not version_ids:
            return PaginatedResponsesResponse(
                form_id=form.id,
                form_title=form.title,
                retention_days=form.retention_days or 90,
                items=[],
                total=0,
                page=page,
                page_size=page_size,
                total_pages=0,
                fields=[]
            )

        all_fields = list(
            db.execute(
                select(Field)
                .where(Field.form_version_id.in_(version_ids))
                .options(selectinload(Field.options))
                .order_by(Field.order_index.asc())
            ).scalars().all()
        )
        field_map = {f.id: f for f in all_fields}

        # Build deduplicated field metadata list (prioritizing latest/active version)
        version_rank = {v.id: idx for idx, v in enumerate(versions)}
        sorted_fields = sorted(
            all_fields,
            key=lambda f: (version_rank.get(f.form_version_id, 999), f.order_index)
        )
        seen_field_keys = set()
        field_metas: List[ResponseFieldMeta] = []
        for f in sorted_fields:
            k = (f.label.strip(), f.field_type.lower())
            if k in seen_field_keys:
                continue
            seen_field_keys.add(k)
            field_metas.append(
                ResponseFieldMeta(
                    field_id=f.id,
                    label=f.label,
                    field_type=f.field_type,
                    options=[opt.label for opt in sorted(f.options, key=lambda o: o.order_index)]
                )
            )
        # Restore logical order_index sort on unique field metas
        meta_order = {f.id: f.order_index for f in all_fields}
        field_metas.sort(key=lambda m: meta_order.get(m.field_id, 0))

        # Build submission filter query
        effective_ts = func.coalesce(Submission.submitted_at, Submission.started_at, Submission.created_at)
        conditions = [Submission.form_version_id.in_(version_ids)]

        if from_dt is not None:
            conditions.append(effective_ts >= from_dt)
        if to_dt is not None:
            conditions.append(effective_ts <= to_dt)

        clean_status = (status_filter or "all").strip().lower()
        if clean_status == "archived":
            conditions.append(Submission.is_archived.is_(True))
        elif not include_archived:
            conditions.append(Submission.is_archived.is_(False))

        if clean_status in ("completed", "submitted"):
            conditions.append(Submission.status == "submitted")
        elif clean_status in ("incomplete", "started", "in_progress"):
            conditions.append(Submission.status.in_(INCOMPLETE_STATUSES))

        # Field-level value filter
        if field_id is not None and field_value is not None and field_value.strip():
            fv = field_value.strip()
            target_field = field_map.get(field_id)
            if target_field:
                matching_field_ids = [
                    f.id for f in all_fields
                    if f.id == field_id or (
                        f.form_version_id != target_field.form_version_id
                        and f.label.strip().lower() == target_field.label.strip().lower()
                        and f.field_type.lower() == target_field.field_type.lower()
                    )
                ]
                ftype = target_field.field_type.lower()
                if ftype in ("dropdown", "radio", "multi_checkbox", "rating"):
                    # Match exact value/label variants to prevent 'Male' matching 'Female'
                    variants = {fv.lower()}
                    for f_obj in all_fields:
                        if f_obj.id in matching_field_ids:
                            for opt in f_obj.options:
                                if opt.label.strip().lower() == fv.lower() or opt.value.strip().lower() == fv.lower():
                                    variants.add(opt.label.strip().lower())
                                    variants.add(opt.value.strip().lower())

                    choice_conds = [func.lower(func.trim(ResponseValue.value_text)).in_(list(variants))]
                    try:
                        num_val = Decimal(fv)
                        choice_conds.append(ResponseValue.value_number == num_val)
                    except Exception:
                        pass
                    # For multi_checkbox JSON arrays, match quoted element case-insensitively
                    for var in variants:
                        choice_conds.append(ResponseValue.value_text.ilike(f'%"{var}"%'))
                        choice_conds.append(cast(ResponseValue.value_json, String).ilike(f'%"{var}"%'))

                    rv_filter = and_(
                        ResponseValue.field_id.in_(matching_field_ids),
                        or_(*choice_conds)
                    )
                else:
                    # Text, email, date, number substring / numeric match
                    text_conds = [
                        ResponseValue.value_text.ilike(f"%{fv}%"),
                        cast(ResponseValue.value_number, String).ilike(f"%{fv}%")
                    ]
                    rv_filter = and_(
                        ResponseValue.field_id.in_(matching_field_ids),
                        or_(*text_conds)
                    )
                conditions.append(Submission.response_values.any(rv_filter))
            else:
                # Field ID doesn't belong to this form -> zero matches
                conditions.append(Submission.id == None)  # noqa: E711

        # Keyword search across response_id or any response_values
        if search and search.strip():
            q = search.strip()
            conditions.append(
                or_(
                    Submission.response_id.ilike(f"%{q}%"),
                    Submission.response_values.any(
                        or_(
                            ResponseValue.value_text.ilike(f"%{q}%"),
                            cast(ResponseValue.value_number, String).ilike(f"%{q}%"),
                            cast(ResponseValue.value_json, String).ilike(f"%{q}%")
                        )
                    )
                )
            )

        base_query = db.query(Submission).filter(and_(*conditions))
        total = base_query.count()
        total_pages = math.ceil(total / page_size) if total > 0 else 0

        subs = (
            base_query
            .order_by(effective_ts.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )

        sub_ids = [s.id for s in subs]
        rv_by_sub: Dict[uuid.UUID, List[ResponseValue]] = defaultdict(list)
        if sub_ids:
            rvs = list(
                db.execute(
                    select(ResponseValue).where(ResponseValue.submission_id.in_(sub_ids))
                ).scalars().all()
            )
            for rv in rvs:
                rv_by_sub[rv.submission_id].append(rv)

        up_files = []
        if sub_ids:
            up_files = (
                db.query(UploadedFile)
                .filter((UploadedFile.form_id == form.id) | (UploadedFile.submission_id.in_(sub_ids)))
                .all()
            )
        file_by_name = {f.stored_name: f for f in up_files}
        file_by_path = {f.file_path: f for f in up_files}

        items: List[PaginatedSubmissionItem] = []
        for sub in subs:
            ver = version_map.get(sub.form_version_id)
            ver_num = ver.version_number if ver else 1
            rv_list = rv_by_sub.get(sub.id, [])

            field_answers: List[SubmissionFieldResponseItem] = []
            answers_map: Dict[str, Any] = {}

            for rv in rv_list:
                f_obj = field_map.get(rv.field_id)
                f_label = f_obj.label if f_obj else f"Field {str(rv.field_id)[:6]}"
                f_type = f_obj.field_type if f_obj else "text"

                val: Any = rv.value_text
                if rv.value_json is not None:
                    val = rv.value_json
                elif rv.value_number is not None:
                    val = float(rv.value_number)

                file_id = None
                file_name = None
                file_size = None
                if f_type == "file_upload" or (isinstance(val, str) and ("uploads/" in val or "_" in val)):
                    stored_key = str(val).replace("uploads/", "").strip()
                    matched_file = file_by_name.get(stored_key) or file_by_path.get(str(val))
                    if matched_file:
                        file_id = matched_file.id
                        file_name = matched_file.original_name
                        file_size = matched_file.file_size

                field_answers.append(
                    SubmissionFieldResponseItem(
                        field_id=rv.field_id,
                        label=f_label,
                        field_type=f_type,
                        value=val,
                        file_id=file_id,
                        file_name=file_name,
                        file_size=file_size
                    )
                )
                answers_map[f_label] = val

            resp_id_display = sub.response_id or f"RESP-{str(sub.id)[:6].upper()}"
            items.append(
                PaginatedSubmissionItem(
                    id=sub.id,
                    submission_id=sub.id,
                    response_id=resp_id_display,
                    version_id=sub.form_version_id,
                    version_number=ver_num,
                    status=sub.status,
                    is_archived=bool(sub.is_archived),
                    archived_at=sub.archived_at,
                    started_at=sub.started_at,
                    submitted_at=sub.submitted_at,
                    completion_time_seconds=sub.completion_time_seconds,
                    respondent_ip=sub.respondent_ip,
                    responses=field_answers,
                    answers=answers_map
                )
            )

        return PaginatedResponsesResponse(
            form_id=form.id,
            form_title=form.title,
            retention_days=form.retention_days or 90,
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            fields=field_metas
        )


analytics_service = AnalyticsService()
