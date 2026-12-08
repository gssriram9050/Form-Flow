"""
Milestone 3 Task 3: Response Export (CSV/JSON) & Response Management Service.

Provides:
- RFC-4180 CSV & structured JSON response exports using real form field labels
- Single submission detail retrieval (GET /responses/{id})
- Owner-verified bulk response deletion with PostgreSQL AuditLog recording
- Form-level retention policy configuration & auto-archiving
"""
import csv
import io
import json
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Dict, Any, Tuple

from fastapi import HTTPException, status
from sqlalchemy import select, func
from sqlalchemy.orm import Session, selectinload

from app.models.form import Form
from app.models.form_version import FormVersion
from app.models.field import Field
from app.models.submission import Submission
from app.models.response_value import ResponseValue
from app.models.uploaded_file import UploadedFile
from app.models.audit_log import AuditLog
from app.schemas.form import SubmissionFieldResponseItem
from app.schemas.analytics import (
    ResponseDetailResponse,
    BulkDeleteResponsesResult,
    RetentionPolicyResponse,
    RetentionApplyResult,
)


class ResponseManagementService:
    """Business logic for Milestone 3 Task 3 response exports, inspection, deletion, and retention."""

    @staticmethod
    def _authorize_owned_form(
        db: Session,
        form_id: uuid.UUID,
        current_user: Any
    ) -> Form:
        """Verify form exists and belongs to the authenticated user (or superuser)."""
        form = db.get(Form, form_id)
        if not form:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Form with ID '{form_id}' not found."
            )

        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required to manage responses for this form."
            )

        if (
            form.created_by is not None
            and form.created_by != current_user.id
            and not getattr(current_user, "is_superuser", False)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to manage responses for this form."
            )
        return form

    @staticmethod
    def _collect_export_dataset(
        db: Session,
        form: Form,
        version_id: Optional[uuid.UUID] = None,
        include_archived: bool = False,
        status_filter: Optional[str] = "completed"
    ) -> Tuple[List[Field], List[Dict[str, Any]]]:
        """
        Gather ordered unique fields and structured response rows for CSV/JSON export.
        """
        versions = list(
            db.execute(
                select(FormVersion)
                .where(FormVersion.form_id == form.id)
                .order_by(FormVersion.version_number.desc())
            ).scalars().all()
        )
        version_map = {v.id: v for v in versions}

        if version_id is not None:
            if version_id not in version_map:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Version '{version_id}' does not belong to form '{form.id}'."
                )
            target_version_ids = [version_id]
        else:
            target_version_ids = [v.id for v in versions]

        if not target_version_ids:
            return [], []

        all_fields = list(
            db.execute(
                select(Field)
                .where(Field.form_version_id.in_(target_version_ids))
                .order_by(Field.order_index.asc())
            ).scalars().all()
        )
        field_by_id = {f.id: f for f in all_fields}

        # Deduplicate fields cleanly across versions, prioritizing active/latest version ordering
        version_rank = {v.id: idx for idx, v in enumerate(versions)}
        sorted_fields = sorted(
            all_fields,
            key=lambda f: (version_rank.get(f.form_version_id, 999), f.order_index)
        )
        seen_labels = set()
        ordered_fields: List[Field] = []
        for f in sorted_fields:
            lbl_key = f.label.strip()
            if lbl_key not in seen_labels:
                seen_labels.add(lbl_key)
                ordered_fields.append(f)
        ordered_fields.sort(key=lambda f: f.order_index)

        # Query matching submissions
        effective_ts = func.coalesce(Submission.submitted_at, Submission.started_at, Submission.created_at)
        stmt = select(Submission).where(Submission.form_version_id.in_(target_version_ids))
        if not include_archived:
            stmt = stmt.where(Submission.is_archived.is_(False))

        clean_status = (status_filter or "completed").strip().lower()
        if clean_status in ("completed", "submitted"):
            stmt = stmt.where(Submission.status == "submitted")
        elif clean_status in ("incomplete", "started", "in_progress"):
            stmt = stmt.where(Submission.status.in_(("incomplete", "started", "in_progress")))

        subs = list(db.execute(stmt.order_by(effective_ts.desc())).scalars().all())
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

        rows: List[Dict[str, Any]] = []
        for sub in subs:
            ver = version_map.get(sub.form_version_id)
            answers_by_label: Dict[str, Any] = {}
            for rv in rv_by_sub.get(sub.id, []):
                f_obj = field_by_id.get(rv.field_id)
                if not f_obj:
                    continue
                val: Any = rv.value_text
                if rv.value_json is not None:
                    val = rv.value_json
                elif rv.value_number is not None:
                    num = float(rv.value_number)
                    val = int(num) if num.is_integer() else num
                answers_by_label[f_obj.label.strip()] = val

            ts_val = sub.submitted_at or sub.started_at or sub.created_at
            rows.append({
                "response_id": sub.response_id or f"RESP-{str(sub.id)[:6].upper()}",
                "submitted_at": ts_val.isoformat() if ts_val else None,
                "version_number": ver.version_number if ver else 1,
                "status": sub.status,
                "answers": answers_by_label,
            })

        return ordered_fields, rows

    def export_csv(
        self,
        db: Session,
        form_id: uuid.UUID,
        current_user: Any,
        version_id: Optional[uuid.UUID] = None,
        include_archived: bool = False,
        status_filter: Optional[str] = "completed"
    ) -> str:
        """Build an RFC-4180 CSV export string using the form's actual field labels as headers."""
        form = self._authorize_owned_form(db, form_id, current_user)
        ordered_fields, rows = self._collect_export_dataset(
            db=db,
            form=form,
            version_id=version_id,
            include_archived=include_archived,
            status_filter=status_filter,
        )

        buf = io.StringIO()
        writer = csv.writer(buf)
        headers = ["Response ID", "Submitted At"] + [f.label for f in ordered_fields]
        writer.writerow(headers)

        for row in rows:
            cells = []
            for f in ordered_fields:
                val = row["answers"].get(f.label.strip())
                if val is None:
                    cells.append("")
                elif isinstance(val, list):
                    cells.append(", ".join(str(item) for item in val))
                else:
                    cells.append(str(val))
            writer.writerow([row["response_id"], row["submitted_at"] or "", *cells])

        return buf.getvalue()

    def export_json(
        self,
        db: Session,
        form_id: uuid.UUID,
        current_user: Any,
        version_id: Optional[uuid.UUID] = None,
        include_archived: bool = False,
        status_filter: Optional[str] = "completed"
    ) -> str:
        """Build a clean JSON export payload containing response_id, submitted_at, and field answers."""
        form = self._authorize_owned_form(db, form_id, current_user)
        ordered_fields, rows = self._collect_export_dataset(
            db=db,
            form=form,
            version_id=version_id,
            include_archived=include_archived,
            status_filter=status_filter,
        )

        payload: List[Dict[str, Any]] = []
        for row in rows:
            item: Dict[str, Any] = {
                "response_id": row["response_id"],
                "submitted_at": row["submitted_at"],
                "version_number": row["version_number"],
            }
            for f in ordered_fields:
                item[f.label] = row["answers"].get(f.label.strip())
            payload.append(item)

        return json.dumps(payload, indent=2, default=str)

    def get_response_detail(
        self,
        db: Session,
        response_identifier: str,
        current_user: Any
    ) -> ResponseDetailResponse:
        """Fetch complete metadata and all submitted field answers for a single response."""
        sub: Optional[Submission] = None
        try:
            sub_uuid = uuid.UUID(str(response_identifier).strip())
            sub = db.get(Submission, sub_uuid)
        except ValueError:
            sub = db.execute(
                select(Submission).where(Submission.response_id == str(response_identifier).strip())
            ).scalar_one_or_none()

        if not sub:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Response '{response_identifier}' not found."
            )

        version = db.get(FormVersion, sub.form_version_id)
        if not version:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Form version not found.")

        form = self._authorize_owned_form(db, version.form_id, current_user)

        fields = list(
            db.execute(
                select(Field)
                .where(Field.form_version_id == version.id)
                .options(selectinload(Field.options))
                .order_by(Field.order_index.asc())
            ).scalars().all()
        )
        field_map = {f.id: f for f in fields}

        rvs = list(
            db.execute(
                select(ResponseValue).where(ResponseValue.submission_id == sub.id)
            ).scalars().all()
        )
        rv_by_field = {rv.field_id: rv for rv in rvs}

        up_files = (
            db.query(UploadedFile)
            .filter((UploadedFile.form_id == form.id) | (UploadedFile.submission_id == sub.id))
            .all()
        )
        file_by_name = {uf.stored_name: uf for uf in up_files}
        file_by_path = {uf.file_path: uf for uf in up_files}

        ordered_answers: List[SubmissionFieldResponseItem] = []
        answers_map: Dict[str, Any] = {}

        # Emit fields in form schema order first, then any orphan historical values
        seen_field_ids = set()
        for f in fields:
            seen_field_ids.add(f.id)
            rv = rv_by_field.get(f.id)
            val: Any = None
            if rv is not None:
                val = rv.value_text
                if rv.value_json is not None:
                    val = rv.value_json
                elif rv.value_number is not None:
                    num = float(rv.value_number)
                    val = int(num) if num.is_integer() else num

            file_id = None
            file_name = None
            file_size = None
            if val is not None and (f.field_type == "file_upload" or (isinstance(val, str) and ("uploads/" in val or "_" in val))):
                stored_key = str(val).replace("uploads/", "").strip()
                matched = file_by_name.get(stored_key) or file_by_path.get(str(val))
                if matched:
                    file_id = matched.id
                    file_name = matched.original_name
                    file_size = matched.file_size

            ordered_answers.append(
                SubmissionFieldResponseItem(
                    field_id=f.id,
                    label=f.label,
                    field_type=f.field_type,
                    value=val,
                    file_id=file_id,
                    file_name=file_name,
                    file_size=file_size,
                )
            )
            answers_map[f.label] = val

        for rv in rvs:
            if rv.field_id in seen_field_ids:
                continue
            f_obj = field_map.get(rv.field_id)
            f_label = f_obj.label if f_obj else f"Field {str(rv.field_id)[:6]}"
            val = rv.value_json if rv.value_json is not None else (
                float(rv.value_number) if rv.value_number is not None else rv.value_text
            )
            ordered_answers.append(
                SubmissionFieldResponseItem(
                    field_id=rv.field_id,
                    label=f_label,
                    field_type=f_obj.field_type if f_obj else "text",
                    value=val,
                )
            )
            answers_map[f_label] = val

        return ResponseDetailResponse(
            id=sub.id,
            submission_id=sub.id,
            form_id=form.id,
            form_title=form.title,
            response_id=sub.response_id or f"RESP-{str(sub.id)[:6].upper()}",
            version_id=sub.form_version_id,
            version_number=version.version_number,
            status=sub.status,
            is_archived=bool(sub.is_archived),
            archived_at=sub.archived_at,
            started_at=sub.started_at,
            submitted_at=sub.submitted_at,
            completion_time_seconds=sub.completion_time_seconds,
            respondent_ip=sub.respondent_ip,
            responses=ordered_answers,
            answers=answers_map,
        )

    def bulk_delete_responses(
        self,
        db: Session,
        response_ids: List[uuid.UUID],
        current_user: Any,
        form_id: Optional[uuid.UUID] = None
    ) -> BulkDeleteResponsesResult:
        """
        Delete multiple selected responses belonging to forms owned by current_user
        and persist an audit log record in `audit_logs`.
        """
        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required to delete responses."
            )

        unique_ids = list(dict.fromkeys(response_ids))
        if not unique_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="At least one response_id must be provided."
            )

        if form_id is not None:
            self._authorize_owned_form(db, form_id, current_user)

        subs = list(
            db.execute(
                select(Submission).where(Submission.id.in_(unique_ids))
            ).scalars().all()
        )
        found_map = {s.id: s for s in subs}
        missing = [str(rid) for rid in unique_ids if rid not in found_map]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Response(s) not found: {', '.join(missing)}"
            )

        version_ids = list({s.form_version_id for s in subs})
        versions = {
            v.id: v
            for v in db.execute(select(FormVersion).where(FormVersion.id.in_(version_ids))).scalars().all()
        }
        subs_by_form: Dict[uuid.UUID, List[Submission]] = defaultdict(list)

        for sub in subs:
            ver = versions.get(sub.form_version_id)
            if not ver:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent form version missing.")
            if form_id is not None and ver.form_id != form_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Response '{sub.id}' does not belong to form '{form_id}'."
                )
            self._authorize_owned_form(db, ver.form_id, current_user)
            subs_by_form[ver.form_id].append(sub)

        # Preserve uploaded_files metadata safely by detaching submission FK before delete
        db.query(UploadedFile).filter(UploadedFile.submission_id.in_(unique_ids)).update(
            {UploadedFile.submission_id: None},
            synchronize_session=False
        )

        created_logs: List[AuditLog] = []
        for f_id, f_subs in subs_by_form.items():
            codes = [s.response_id or str(s.id) for s in f_subs]
            target_str_ids = [str(s.id) for s in f_subs]
            audit_entry = AuditLog(
                user_id=current_user.id,
                form_id=f_id,
                action="BULK_DELETE_RESPONSES",
                target_ids=target_str_ids,
                details=f"Deleted {len(f_subs)} response(s): {', '.join(codes)}"
            )
            db.add(audit_entry)
            created_logs.append(audit_entry)

        for sub in subs:
            db.delete(sub)

        db.commit()
        for entry in created_logs:
            db.refresh(entry)

        return BulkDeleteResponsesResult(
            deleted_count=len(subs),
            deleted_ids=[s.id for s in subs],
            audit_log_id=created_logs[0].id,
            message=f"Successfully deleted {len(subs)} response(s) and recorded audit log."
        )

    def update_retention_policy(
        self,
        db: Session,
        form_id: uuid.UUID,
        retention_days: int,
        current_user: Any
    ) -> RetentionPolicyResponse:
        """Save the auto-archive retention window (in days) on a form and log the change."""
        form = self._authorize_owned_form(db, form_id, current_user)
        form.retention_days = retention_days

        audit_entry = AuditLog(
            user_id=current_user.id,
            form_id=form.id,
            action="RETENTION_POLICY_UPDATED",
            target_ids=[str(form.id)],
            details=f"Updated auto-archive retention policy to {retention_days} days."
        )
        db.add(audit_entry)
        db.commit()
        db.refresh(form)

        return RetentionPolicyResponse(
            form_id=form.id,
            retention_days=form.retention_days or retention_days,
            message=f"Retention policy saved ({retention_days} days)."
        )

    def apply_retention_policy(
        self,
        db: Session,
        form_id: uuid.UUID,
        current_user: Any,
        override_days: Optional[int] = None
    ) -> RetentionApplyResult:
        """
        Auto-archive non-archived responses older than `retention_days` on the form
        and record an audit log entry in `audit_logs`.
        """
        form = self._authorize_owned_form(db, form_id, current_user)
        days = override_days if override_days is not None else (form.retention_days or 90)
        if override_days is not None and override_days != form.retention_days:
            form.retention_days = override_days

        version_ids = list(
            db.execute(
                select(FormVersion.id).where(FormVersion.form_id == form.id)
            ).scalars().all()
        )
        if not version_ids:
            db.commit()
            return RetentionApplyResult(
                form_id=form.id,
                retention_days=days,
                archived_count=0,
                archived_ids=[],
                audit_log_id=None,
                message=f"No responses older than {days} days found to archive."
            )

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=days)
        effective_ts = func.coalesce(Submission.submitted_at, Submission.started_at, Submission.created_at)

        candidates = list(
            db.execute(
                select(Submission).where(
                    Submission.form_version_id.in_(version_ids),
                    Submission.is_archived.is_(False),
                    effective_ts < cutoff
                )
            ).scalars().all()
        )

        archived_ids: List[uuid.UUID] = []
        codes: List[str] = []
        for sub in candidates:
            sub.is_archived = True
            sub.archived_at = now
            archived_ids.append(sub.id)
            codes.append(sub.response_id or str(sub.id))

        audit_log_id: Optional[uuid.UUID] = None
        if archived_ids:
            audit_entry = AuditLog(
                user_id=current_user.id,
                form_id=form.id,
                action="AUTO_ARCHIVE_RETENTION",
                target_ids=[str(sid) for sid in archived_ids],
                details=f"Auto-archived {len(archived_ids)} response(s) older than {days} days: {', '.join(codes)}"
            )
            db.add(audit_entry)
            db.commit()
            db.refresh(audit_entry)
            audit_log_id = audit_entry.id
        else:
            db.commit()

        return RetentionApplyResult(
            form_id=form.id,
            retention_days=days,
            archived_count=len(archived_ids),
            archived_ids=archived_ids,
            audit_log_id=audit_log_id,
            message=(
                f"Archived {len(archived_ids)} response(s) older than {days} days."
                if archived_ids
                else f"No active responses older than {days} days matched retention archival."
            )
        )


response_management_service = ResponseManagementService()
