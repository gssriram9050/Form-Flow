"""
Form Management and Versioning Service.
"""
import uuid
import re
from decimal import Decimal
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Union, Dict, Any, Tuple
from fastapi import HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import select, func, and_
from sqlalchemy.orm import Session, selectinload

from app.models.form import Form
from app.models.form_version import FormVersion
from app.models.field import Field
from app.models.field_option import FieldOption
from app.models.conditional_rule import ConditionalRule
from app.models.submission import Submission
from app.models.response_value import ResponseValue
from app.models.uploaded_file import UploadedFile
from app.schemas.conditional_rule import (
    ConditionalRuleCreate,
    ConditionalRuleUpdate,
    ConditionalRuleResponse,
)
from app.services.conditional_engine import compute_form_state
from app.services.field_validator import validate_field_value
from app.schemas.form import (
    FormCreate,
    FormUpdate,
    FormResponse,
    FormDetailResponse,
    FormVersionSummary,
    FormVersionDetailResponse,
    ConditionalRuleResponse,
    GenerateLinkResponse,
    PublicFormResponse,
    PublicField,
    PublicFieldOption,
    PublicRule,
    PublicStartResponse,
    PublicSubmissionCreate,
    PublicSubmissionResponse,
    SubmissionFieldResponseItem,
    SubmissionDetailItem,
    FormSubmissionsListResponse,
)
from app.schemas.field import FieldCreate, FieldUpdate, FieldReorderRequest, FieldResponse


def slugify_name(text: str) -> str:
    """Generate a clean URL-safe and JSON-safe identifier string."""
    clean = re.sub(r"[^\w\s-]", "", text.strip().lower())
    clean = re.sub(r"[\s_-]+", "_", clean)
    return clean[:50] or "field"


class FormService:
    """Business service governing dynamic forms, field components, and version snapshots."""

    @staticmethod
    def get_form_or_404(db: Session, form_id: Union[str, uuid.UUID]) -> Form:
        """Fetch a Form by UUID or raise HTTP 404 Not Found."""
        if isinstance(form_id, str):
            try:
                form_id = uuid.UUID(form_id)
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Invalid Form UUID format: '{form_id}'"
                )
        form = db.get(Form, form_id)
        if not form or not form.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Form with ID '{form_id}' not found."
            )
        return form

    @staticmethod
    def get_active_or_latest_version(db: Session, form: Form) -> FormVersion:
        """
        Locate the active published version for respondent view,
        or the latest draft version for form builders.
        """
        if form.status.lower() == "draft":
            # In draft mode, retrieve the latest draft version under construction
            stmt_draft = (
                select(FormVersion)
                .where(and_(FormVersion.form_id == form.id, FormVersion.status == "draft"))
                .order_by(FormVersion.version_number.desc())
            )
            draft_ver = db.execute(stmt_draft).scalars().first()
            if draft_ver:
                return draft_ver

        # Try finding published active version
        stmt = (
            select(FormVersion)
            .where(and_(FormVersion.form_id == form.id, FormVersion.is_active.is_(True)))
            .order_by(FormVersion.version_number.desc())
        )
        version = db.execute(stmt).scalars().first()
        if not version:
            # Fall back to latest version
            stmt_latest = (
                select(FormVersion)
                .where(FormVersion.form_id == form.id)
                .order_by(FormVersion.version_number.desc())
            )
            version = db.execute(stmt_latest).scalars().first()

        if not version:
            # Auto-provision v1 draft if somehow missing
            version = FormVersion(
                form_id=form.id,
                version_number=1,
                title=form.title,
                description=form.description,
                status="draft",
                is_published=False,
                is_active=False
            )
            db.add(version)
            db.commit()
            db.refresh(version)

        return version

    @staticmethod
    def ensure_draft_version(db: Session, form: Form) -> FormVersion:
        """
        Version Management:
        When editing a published form, do not modify the existing published version.
        Instead, provision/switch to a new draft FormVersion (version_number + 1)
        cloning all question fields, field_options, and conditional_rules.
        """
        if form.status.lower() == "archived":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot modify form in '{form.status}' status. Only 'draft' forms can be modified."
            )

        # Check if there is already an active draft version for this form
        stmt = (
            select(FormVersion)
            .where(and_(FormVersion.form_id == form.id, FormVersion.status == "draft"))
            .order_by(FormVersion.version_number.desc())
        )
        existing_draft = db.execute(stmt).scalars().first()
        if existing_draft:
            return existing_draft

        # Form is published and has no draft version: clone active version into a new draft snapshot
        active_version = FormService.get_active_or_latest_version(db, form)

        max_ver_stmt = select(func.coalesce(func.max(FormVersion.version_number), 1)).where(
            FormVersion.form_id == form.id
        )
        max_ver = db.execute(max_ver_stmt).scalar() or 1
        new_version_num = max_ver + 1

        new_draft = FormVersion(
            form_id=form.id,
            version_number=new_version_num,
            title=form.title,
            description=form.description,
            status="draft",
            is_published=False,
            is_active=False
        )
        db.add(new_draft)
        db.flush()

        # Clone fields and their options from the active version
        fields_stmt = (
            select(Field)
            .where(Field.form_version_id == active_version.id)
            .options(selectinload(Field.options))
            .order_by(Field.order_index.asc())
        )
        old_fields = db.execute(fields_stmt).scalars().all()
        field_id_map = {}

        for old_field in old_fields:
            cloned_field = Field(
                form_version_id=new_draft.id,
                name=old_field.name,
                label=old_field.label,
                field_type=old_field.field_type,
                placeholder=old_field.placeholder,
                help_text=old_field.help_text,
                is_required=old_field.is_required,
                is_hidden=old_field.is_hidden,
                order_index=old_field.order_index,
                validation_config=old_field.validation_config or {}
            )
            db.add(cloned_field)
            db.flush()
            field_id_map[old_field.id] = cloned_field.id

            for old_opt in old_field.options:
                cloned_opt = FieldOption(
                    field_id=cloned_field.id,
                    label=old_opt.label,
                    value=old_opt.value,
                    order_index=old_opt.order_index,
                    is_default=old_opt.is_default
                )
                db.add(cloned_opt)

        # Clone conditional rules from active version
        rules_stmt = select(ConditionalRule).where(ConditionalRule.form_version_id == active_version.id)
        old_rules = db.execute(rules_stmt).scalars().all()
        for old_rule in old_rules:
            new_trigger = field_id_map.get(old_rule.trigger_field_id, old_rule.trigger_field_id)
            new_target = field_id_map.get(old_rule.target_field_id, old_rule.target_field_id)
            cloned_rule = ConditionalRule(
                form_version_id=new_draft.id,
                name=old_rule.name,
                trigger_field_id=new_trigger,
                operator=old_rule.operator,
                comparison_value=old_rule.comparison_value,
                target_field_id=new_target,
                action=old_rule.action
            )
            db.add(cloned_rule)

        form.status = "draft"
        form.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(new_draft)
        db.refresh(form)
        return new_draft

    # -------------------------------------------------------------------------
    # Create Form API (POST /forms)
    # -------------------------------------------------------------------------
    @staticmethod
    def create_form(
        db: Session,
        form_in: FormCreate,
        owner_id: Optional[uuid.UUID] = None
    ) -> Form:
        """
        Create a new master form in 'draft' status and initialize version 1.
        """
        form = Form(
            title=form_in.title.strip(),
            description=form_in.description.strip() if form_in.description else None,
            owner_id=owner_id,
            status="draft",
            is_active=True
        )
        db.add(form)
        db.flush()  # Generate form.id

        # Initialize Version 1 snapshot
        initial_version = FormVersion(
            form_id=form.id,
            version_number=1,
            title=form.title,
            description=form.description,
            status="draft",
            is_published=False,
            is_active=False
        )
        db.add(initial_version)
        db.commit()
        db.refresh(form)
        return form

    # -------------------------------------------------------------------------
    # Get Form API (GET /forms/{id})
    # -------------------------------------------------------------------------
    @staticmethod
    def get_form_schema(db: Session, form_id: Union[str, uuid.UUID]) -> FormDetailResponse:
        """
        Fetch form details with all associated fields, options, and active version metadata.
        """
        form = FormService.get_form_or_404(db, form_id)
        version = FormService.get_active_or_latest_version(db, form)

        # Eagerly load fields and options ordered by display order
        fields_stmt = (
            select(Field)
            .where(Field.form_version_id == version.id)
            .options(selectinload(Field.options))
            .order_by(Field.order_index.asc())
        )
        fields = list(db.execute(fields_stmt).scalars().all())

        # Load conditional rules for this form version
        rules_stmt = (
            select(ConditionalRule)
            .where(ConditionalRule.form_version_id == version.id)
            .order_by(ConditionalRule.created_at.asc())
        )
        rules = list(db.execute(rules_stmt).scalars().all())

        return FormDetailResponse(
            id=form.id,
            title=form.title,
            description=form.description,
            status=form.status,
            owner_id=form.owner_id,
            is_active=form.is_active,
            created_at=form.created_at,
            updated_at=form.updated_at,
            current_version_number=version.version_number,
            version_id=version.id,
            version_number=version.version_number,
            shareable_slug=version.shareable_slug,
            fields=[
                FieldResponse(
                    id=f.id,
                    form_version_id=f.form_version_id,
                    name=f.name,
                    label=f.label,
                    field_type=f.field_type,
                    placeholder=f.placeholder,
                    help_text=f.help_text,
                    is_required=f.is_required,
                    is_hidden=f.is_hidden,
                    display_order=f.order_index,
                    validation_config=f.validation_config or {},
                    options=sorted(f.options, key=lambda opt: opt.order_index)
                )
                for f in fields
            ],
            conditional_rules=[
                ConditionalRuleResponse(
                    id=r.id,
                    form_version_id=r.form_version_id,
                    name=r.name,
                    trigger_field_id=r.trigger_field_id,
                    operator=r.operator,
                    comparison_value=r.comparison_value,
                    target_field_id=r.target_field_id,
                    action=r.action
                )
                for r in rules
            ]
        )

    # -------------------------------------------------------------------------
    # Update Form API (PUT /forms/{id})
    # -------------------------------------------------------------------------
    @staticmethod
    def update_form(
        db: Session,
        form_id: Union[str, uuid.UUID],
        form_in: FormUpdate
    ) -> Form:
        """
        Update form title and description.
        If form is published, provisions a new draft version (version + 1)
        so that active published snapshots and historical submissions are never mutated.
        If form is archived, rejects modification.
        """
        form = FormService.get_form_or_404(db, form_id)

        # Enforce archived restriction
        if form.status.lower() == "archived":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot modify form in '{form.status}' status. Only 'draft' forms can be modified."
            )

        # If published, switch to new draft version
        if form.status.lower() == "published":
            version = FormService.ensure_draft_version(db, form)
        else:
            version = FormService.get_active_or_latest_version(db, form)

        if form_in.title is not None:
            form.title = form_in.title.strip()
        if form_in.description is not None:
            form.description = form_in.description.strip()

        # Update draft version snapshot metadata
        if version and version.status.lower() == "draft":
            if form_in.title is not None:
                version.title = form.title
            if form_in.description is not None:
                version.description = form.description

        form.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(form)
        return form

    # -------------------------------------------------------------------------
    # Archive Form API (PATCH /forms/{id}/archive)
    # -------------------------------------------------------------------------
    @staticmethod
    def archive_form(db: Session, form_id: Union[str, uuid.UUID]) -> Form:
        """
        Change form status to 'archived'. Archived forms reject any new submissions.
        """
        form = FormService.get_form_or_404(db, form_id)
        form.status = "archived"
        form.updated_at = datetime.now(timezone.utc)

        # Mark all versions as archived
        stmt = select(FormVersion).where(FormVersion.form_id == form.id)
        for ver in db.execute(stmt).scalars().all():
            ver.status = "archived"
            ver.is_active = False

        db.commit()
        db.refresh(form)
        return form

    # -------------------------------------------------------------------------
    # Add Field API (POST /forms/{id}/fields)
    # -------------------------------------------------------------------------
    @staticmethod
    def add_field(
        db: Session,
        form_id: Union[str, uuid.UUID],
        field_in: FieldCreate
    ) -> FieldResponse:
        """
        Add a new question field to a draft form version.
        If the form is published, provisions a new draft version (version + 1)
        so the published version remains immutable.
        """
        form = FormService.get_form_or_404(db, form_id)

        if form.status.lower() == "archived":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Fields cannot be added to an archived form."
            )

        version = FormService.ensure_draft_version(db, form)

        # Compute next sequential display_order if not provided
        if field_in.display_order is not None:
            order = field_in.display_order
        else:
            max_order_stmt = select(func.coalesce(func.max(Field.order_index), -1)).where(
                Field.form_version_id == version.id
            )
            max_order = db.execute(max_order_stmt).scalar()
            order = max_order + 1

        # Generate a unique programmatic field name
        base_name = slugify_name(field_in.name or field_in.label)
        field_name = base_name
        name_count = 1
        while True:
            exists_stmt = select(Field.id).where(
                and_(Field.form_version_id == version.id, Field.name == field_name)
            )
            if not db.execute(exists_stmt).scalar():
                break
            field_name = f"{base_name}_{name_count}"
            name_count += 1

        # Instantiate Field model
        db_field = Field(
            form_version_id=version.id,
            name=field_name,
            label=field_in.label.strip(),
            field_type=field_in.field_type.lower(),
            placeholder=field_in.placeholder.strip() if field_in.placeholder else None,
            help_text=field_in.help_text.strip() if field_in.help_text else None,
            is_required=field_in.is_required,
            is_hidden=field_in.is_hidden,
            order_index=order,
            validation_config=field_in.validation_config or {}
        )
        db.add(db_field)
        db.flush()

        # Handle options for dropdown / checkbox types
        options_created: List[FieldOption] = []
        if field_in.options:
            for idx, opt_in in enumerate(field_in.options):
                opt = FieldOption(
                    field_id=db_field.id,
                    label=opt_in.label.strip(),
                    value=opt_in.value.strip(),
                    order_index=opt_in.order_index if opt_in.order_index is not None else idx,
                    is_default=opt_in.is_default
                )
                db.add(opt)
                options_created.append(opt)

        form.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(db_field)

        return FieldResponse(
            id=db_field.id,
            form_version_id=db_field.form_version_id,
            name=db_field.name,
            label=db_field.label,
            field_type=db_field.field_type,
            placeholder=db_field.placeholder,
            help_text=db_field.help_text,
            is_required=db_field.is_required,
            is_hidden=db_field.is_hidden,
            display_order=db_field.order_index,
            validation_config=db_field.validation_config or {},
            options=sorted(db_field.options, key=lambda o: o.order_index)
        )

    # -------------------------------------------------------------------------
    # Update Field API (PUT /fields/{id})
    # -------------------------------------------------------------------------
    @staticmethod
    def update_field(
        db: Session,
        field_id: Union[str, uuid.UUID],
        field_in: FieldUpdate
    ) -> FieldResponse:
        """
        Update an existing question field (label, type, placeholder, required, options).
        If the form is published, provisions a new draft version (v+1).
        """
        if isinstance(field_id, str):
            try:
                field_id = uuid.UUID(field_id)
            except ValueError:
                raise HTTPException(status_code=404, detail="Invalid Field UUID format.")

        field = db.get(Field, field_id)
        if not field:
            raise HTTPException(status_code=404, detail=f"Field with ID '{field_id}' not found.")

        version = db.get(FormVersion, field.form_version_id)
        form = db.get(Form, version.form_id) if version else None

        if form:
            if form.status.lower() == "archived":
                raise HTTPException(status_code=400, detail="Cannot update fields on an archived form.")
            if form.status.lower() == "published":
                draft_ver = FormService.ensure_draft_version(db, form)
                matching = db.execute(
                    select(Field).where(and_(Field.form_version_id == draft_ver.id, Field.name == field.name))
                ).scalars().first()
                if matching:
                    field = matching

        if field_in.label is not None:
            field.label = field_in.label.strip()
        if field_in.field_type is not None:
            field.field_type = field_in.field_type.strip().lower()
        if field_in.placeholder is not None:
            field.placeholder = field_in.placeholder.strip() if field_in.placeholder else None
        if field_in.help_text is not None:
            field.help_text = field_in.help_text.strip() if field_in.help_text else None
        if field_in.is_required is not None:
            field.is_required = field_in.is_required
        if field_in.is_hidden is not None:
            field.is_hidden = field_in.is_hidden
        if field_in.display_order is not None:
            field.order_index = field_in.display_order
        if field_in.validation_config is not None:
            field.validation_config = field_in.validation_config

        if field_in.options is not None:
            # Replace options
            del_stmt = select(FieldOption).where(FieldOption.field_id == field.id)
            for old_o in db.execute(del_stmt).scalars().all():
                db.delete(old_o)
            db.flush()
            for idx, opt_in in enumerate(field_in.options):
                opt = FieldOption(
                    field_id=field.id,
                    label=opt_in.label.strip(),
                    value=opt_in.value.strip(),
                    order_index=opt_in.order_index if opt_in.order_index is not None else idx,
                    is_default=opt_in.is_default
                )
                db.add(opt)

        if form:
            form.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(field)

        return FieldResponse(
            id=field.id,
            form_version_id=field.form_version_id,
            name=field.name,
            label=field.label,
            field_type=field.field_type,
            placeholder=field.placeholder,
            help_text=field.help_text,
            is_required=field.is_required,
            is_hidden=field.is_hidden,
            display_order=field.order_index,
            validation_config=field.validation_config or {},
            options=sorted(field.options, key=lambda o: o.order_index)
        )

    # -------------------------------------------------------------------------
    # Remove Field API (DELETE /fields/{id})
    # -------------------------------------------------------------------------
    @staticmethod
    def remove_field(db: Session, field_id: Union[str, uuid.UUID]) -> dict:
        """
        Remove field from draft form. Cascades options deletion.
        """
        if isinstance(field_id, str):
            try:
                field_id = uuid.UUID(field_id)
            except ValueError:
                raise HTTPException(status_code=404, detail="Invalid Field UUID format.")

        field = db.get(Field, field_id)
        if not field:
            raise HTTPException(status_code=404, detail=f"Field with ID '{field_id}' not found.")

        # Check form status
        version = db.get(FormVersion, field.form_version_id)
        if version:
            form = db.get(Form, version.form_id)
            if form:
                if form.status.lower() == "archived":
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Cannot remove field from an archived form."
                    )
                if form.status.lower() == "published":
                    # Create new draft version (v+1) and delete field from new draft
                    draft_ver = FormService.ensure_draft_version(db, form)
                    matching_field = db.execute(
                        select(Field).where(and_(Field.form_version_id == draft_ver.id, Field.name == field.name))
                    ).scalars().first()
                    if matching_field:
                        field = matching_field

        form_ver_id = field.form_version_id
        db.delete(field)
        db.commit()

        # Recompact order_index for remaining fields
        remaining_stmt = (
            select(Field)
            .where(Field.form_version_id == form_ver_id)
            .order_by(Field.order_index.asc())
        )
        remaining = db.execute(remaining_stmt).scalars().all()
        for idx, fld in enumerate(remaining):
            fld.order_index = idx
        db.commit()

        return {"message": "Field and related options removed successfully.", "field_id": str(field_id)}

    # -------------------------------------------------------------------------
    # Reorder Fields API (PATCH /forms/{id}/reorder-fields)
    # -------------------------------------------------------------------------
    @staticmethod
    def reorder_fields(
        db: Session,
        form_id: Union[str, uuid.UUID],
        reorder_in: FieldReorderRequest
    ) -> FormDetailResponse:
        """
        Accept new field sequence, update display_order values, and return updated schema.
        If form is published, provisions a new draft version (v+1) first.
        """
        form = FormService.get_form_or_404(db, form_id)

        if form.status.lower() == "archived":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Fields cannot be reordered on an archived form."
            )

        version = FormService.ensure_draft_version(db, form)
        fields_stmt = select(Field).where(Field.form_version_id == version.id)
        fields_map = {f.id: f for f in db.execute(fields_stmt).scalars().all()}
        fields_by_name = {f.name: f for f in fields_map.values()}

        if reorder_in.field_ids:
            for idx, fid in enumerate(reorder_in.field_ids):
                if fid in fields_map:
                    fields_map[fid].order_index = idx
                else:
                    old_f = db.get(Field, fid)
                    if old_f and old_f.name in fields_by_name:
                        fields_by_name[old_f.name].order_index = idx
        elif reorder_in.items:
            for item in reorder_in.items:
                if item.field_id in fields_map:
                    fields_map[item.field_id].order_index = item.display_order
                else:
                    old_f = db.get(Field, item.field_id)
                    if old_f and old_f.name in fields_by_name:
                        fields_by_name[old_f.name].order_index = item.display_order

        form.updated_at = datetime.now(timezone.utc)
        db.commit()

        return FormService.get_form_schema(db, form.id)

    # -------------------------------------------------------------------------
    # Conditional Rule Management APIs
    # -------------------------------------------------------------------------
    @staticmethod
    def create_conditional_rule(
        db: Session,
        form_id: Union[str, uuid.UUID],
        rule_in: ConditionalRuleCreate
    ) -> ConditionalRule:
        """
        Create a new conditional rule on the draft form version.
        Enforces:
        1. Both trigger_field_id and target_field_id exist in the same form version.
        2. A rule cannot point to itself (trigger != target).
        3. Operator in: equals, not_equals, contains, greater_than, is_empty.
        4. Action in: show, hide, require.
        """
        form = FormService.get_form_or_404(db, form_id)

        if form.status.lower() == "archived":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot add conditional rules to an archived form."
            )

        if form.status.lower() == "published":
            version = FormService.ensure_draft_version(db, form)
            trigger = db.get(Field, rule_in.trigger_field_id)
            target = db.get(Field, rule_in.target_field_id)
            if trigger and trigger.form_version_id != version.id:
                matching_trig = db.execute(
                    select(Field).where(and_(Field.form_version_id == version.id, Field.name == trigger.name))
                ).scalars().first()
                if matching_trig:
                    rule_in.trigger_field_id = matching_trig.id
            if target and target.form_version_id != version.id:
                matching_targ = db.execute(
                    select(Field).where(and_(Field.form_version_id == version.id, Field.name == target.name))
                ).scalars().first()
                if matching_targ:
                    rule_in.target_field_id = matching_targ.id
        else:
            version = FormService.get_active_or_latest_version(db, form)

        if rule_in.trigger_field_id == rule_in.target_field_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A conditional rule cannot target itself (trigger_field_id and target_field_id must be different)."
            )

        trigger = db.get(Field, rule_in.trigger_field_id)
        if not trigger or trigger.form_version_id != version.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Trigger field '{rule_in.trigger_field_id}' does not exist in form version {version.version_number}."
            )

        target = db.get(Field, rule_in.target_field_id)
        if not target or target.form_version_id != version.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Target field '{rule_in.target_field_id}' does not exist in form version {version.version_number}."
            )

        rule = ConditionalRule(
            form_version_id=version.id,
            name=rule_in.name,
            trigger_field_id=rule_in.trigger_field_id,
            operator=rule_in.operator,
            comparison_value=rule_in.comparison_value,
            target_field_id=rule_in.target_field_id,
            action=rule_in.action
        )
        db.add(rule)
        form.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(rule)
        return rule

    @staticmethod
    def get_form_rules(
        db: Session,
        form_id: Union[str, uuid.UUID]
    ) -> List[ConditionalRule]:
        """Fetch all conditional rules for the form's active or draft version."""
        form = FormService.get_form_or_404(db, form_id)
        version = FormService.get_active_or_latest_version(db, form)
        stmt = (
            select(ConditionalRule)
            .where(ConditionalRule.form_version_id == version.id)
            .order_by(ConditionalRule.created_at.asc())
        )
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def update_conditional_rule(
        db: Session,
        rule_id: Union[str, uuid.UUID],
        rule_in: ConditionalRuleUpdate
    ) -> ConditionalRule:
        """Update an existing conditional rule. Branches new draft version if form is published."""
        if isinstance(rule_id, str):
            try:
                rule_id = uuid.UUID(rule_id)
            except ValueError:
                raise HTTPException(status_code=404, detail="Invalid Rule UUID format.")

        rule = db.get(ConditionalRule, rule_id)
        if not rule:
            raise HTTPException(status_code=404, detail=f"Conditional rule with ID '{rule_id}' not found.")

        version = db.get(FormVersion, rule.form_version_id)
        old_trig_field = db.get(Field, rule.trigger_field_id)
        old_targ_field = db.get(Field, rule.target_field_id)
        if version:
            form = db.get(Form, version.form_id)
            if form:
                if form.status.lower() == "archived":
                    raise HTTPException(status_code=400, detail="Cannot update rules on an archived form.")
                if form.status.lower() == "published":
                    draft_ver = FormService.ensure_draft_version(db, form)
                    draft_fields = list(
                        db.execute(select(Field).where(Field.form_version_id == draft_ver.id)).scalars().all()
                    )
                    by_name = {f.name: f.id for f in draft_fields}
                    cloned_trig_id = by_name.get(old_trig_field.name) if old_trig_field else None
                    cloned_targ_id = by_name.get(old_targ_field.name) if old_targ_field else None

                    matching = db.execute(
                        select(ConditionalRule).where(
                            and_(
                                ConditionalRule.form_version_id == draft_ver.id,
                                ConditionalRule.trigger_field_id == cloned_trig_id,
                                ConditionalRule.target_field_id == cloned_targ_id,
                                ConditionalRule.operator == rule.operator,
                                ConditionalRule.action == rule.action
                            )
                        )
                    ).scalars().first()
                    if matching:
                        rule = matching
                        version = draft_ver

                    if rule_in.trigger_field_id:
                        req_trig = db.get(Field, rule_in.trigger_field_id)
                        if req_trig and req_trig.name in by_name:
                            rule_in.trigger_field_id = by_name[req_trig.name]
                    if rule_in.target_field_id:
                        req_targ = db.get(Field, rule_in.target_field_id)
                        if req_targ and req_targ.name in by_name:
                            rule_in.target_field_id = by_name[req_targ.name]

        new_trigger_id = rule_in.trigger_field_id or rule.trigger_field_id
        new_target_id = rule_in.target_field_id or rule.target_field_id
        new_operator = rule_in.operator or rule.operator
        new_action = rule_in.action or rule.action

        if new_trigger_id == new_target_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A conditional rule cannot target itself (trigger_field_id and target_field_id must be different)."
            )

        if version:
            trigger = db.get(Field, new_trigger_id)
            if not trigger or trigger.form_version_id != version.id:
                raise HTTPException(status_code=400, detail="Trigger field does not exist in this form version.")
            target = db.get(Field, new_target_id)
            if not target or target.form_version_id != version.id:
                raise HTTPException(status_code=400, detail="Target field does not exist in this form version.")

        rule.trigger_field_id = new_trigger_id
        rule.target_field_id = new_target_id
        rule.operator = new_operator
        rule.action = new_action
        if rule_in.comparison_value is not None:
            rule.comparison_value = rule_in.comparison_value
        elif rule_in.operator == "is_empty":
            rule.comparison_value = None
        if rule_in.name is not None:
            rule.name = rule_in.name

        db.commit()
        db.refresh(rule)
        return rule

    @staticmethod
    def delete_conditional_rule(
        db: Session,
        rule_id: Union[str, uuid.UUID]
    ) -> dict:
        """Remove a conditional rule from PostgreSQL. Branches new draft version if form is published."""
        if isinstance(rule_id, str):
            try:
                rule_id = uuid.UUID(rule_id)
            except ValueError:
                raise HTTPException(status_code=404, detail="Invalid Rule UUID format.")

        rule = db.get(ConditionalRule, rule_id)
        if not rule:
            raise HTTPException(status_code=404, detail=f"Conditional rule with ID '{rule_id}' not found.")

        version = db.get(FormVersion, rule.form_version_id)
        if version:
            form = db.get(Form, version.form_id)
            if form:
                if form.status.lower() == "archived":
                    raise HTTPException(status_code=400, detail="Cannot delete rules from an archived form.")
                if form.status.lower() == "published":
                    old_trig = db.get(Field, rule.trigger_field_id)
                    old_targ = db.get(Field, rule.target_field_id)
                    draft_ver = FormService.ensure_draft_version(db, form)
                    draft_fields = list(
                        db.execute(select(Field).where(Field.form_version_id == draft_ver.id)).scalars().all()
                    )
                    by_name = {f.name: f.id for f in draft_fields}
                    cloned_trig_id = by_name.get(old_trig.name) if old_trig else None
                    cloned_targ_id = by_name.get(old_targ.name) if old_targ else None
                    matching = db.execute(
                        select(ConditionalRule).where(
                            and_(
                                ConditionalRule.form_version_id == draft_ver.id,
                                ConditionalRule.trigger_field_id == cloned_trig_id,
                                ConditionalRule.target_field_id == cloned_targ_id,
                                ConditionalRule.operator == rule.operator,
                                ConditionalRule.action == rule.action
                            )
                        )
                    ).scalars().first()
                    if matching:
                        rule = matching

        db.delete(rule)
        db.commit()
        return {"message": "Conditional rule removed successfully.", "rule_id": str(rule_id)}

    # -------------------------------------------------------------------------
    # Publish Form API (POST /forms/{id}/publish)
    # -------------------------------------------------------------------------
    @staticmethod
    def publish_form(db: Session, form_id: Union[str, uuid.UUID]) -> FormDetailResponse:
        """
        Check form is draft, mark version as active, generate published snapshot,
        and update form status to 'published'.
        """
        form = FormService.get_form_or_404(db, form_id)

        if form.status.lower() != "draft":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Only draft forms can be published (current: '{form.status}')."
            )

        # Deactivate all existing versions for this form
        deactivate_stmt = select(FormVersion).where(FormVersion.form_id == form.id)
        for ver in db.execute(deactivate_stmt).scalars().all():
            ver.is_active = False

        # Get latest version to publish
        current_version = FormService.get_active_or_latest_version(db, form)
        current_version.is_active = True
        current_version.is_published = True
        current_version.status = "published"
        current_version.published_at = datetime.now(timezone.utc)

        # Transition parent form status to published
        form.status = "published"
        form.updated_at = datetime.now(timezone.utc)

        db.commit()
        db.refresh(form)
        return FormService.get_form_schema(db, form.id)

    # -------------------------------------------------------------------------
    # Create New Draft API (POST /forms/{id}/new-draft)
    # -------------------------------------------------------------------------
    @staticmethod
    def create_new_draft(db: Session, form_id: Union[str, uuid.UUID]) -> FormDetailResponse:
        """
        Explicitly create a new draft version for a published form (POST /forms/{id}/new-draft).
        """
        form = FormService.get_form_or_404(db, form_id)
        if form.status.lower() == "archived":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot create a new draft for an archived form."
            )
        FormService.ensure_draft_version(db, form)
        return FormService.get_form_schema(db, form.id)

    # -------------------------------------------------------------------------
    # Version History API (GET /forms/{id}/versions)
    # -------------------------------------------------------------------------
    @staticmethod
    def get_form_versions(
        db: Session,
        form_id: Union[str, uuid.UUID]
    ) -> List[FormVersionSummary]:
        """
        Fetch all version snapshots for a form with publish dates and active status.
        """
        form = FormService.get_form_or_404(db, form_id)
        stmt = (
            select(FormVersion)
            .where(FormVersion.form_id == form.id)
            .order_by(FormVersion.version_number.desc())
        )
        versions = db.execute(stmt).scalars().all()
        return [FormVersionSummary.model_validate(v) for v in versions]

    # -------------------------------------------------------------------------
    # List Forms with Search & Status Filtering
    # -------------------------------------------------------------------------
    @staticmethod
    def list_forms(
        db: Session,
        owner_id: Optional[uuid.UUID] = None,
        search: Optional[str] = None,
        status_filter: Optional[str] = None
    ) -> List[FormResponse]:
        """
        List forms with optional user ownership, title search, and status filtering.
        """
        stmt = select(Form).where(Form.is_active.is_(True))

        if owner_id:
            stmt = stmt.where(Form.owner_id == owner_id)
        if status_filter:
            stmt = stmt.where(Form.status == status_filter.lower())
        if search:
            query_wildcard = f"%{search.strip().lower()}%"
            stmt = stmt.where(
                func.lower(Form.title).ilike(query_wildcard) |
                func.lower(func.coalesce(Form.description, "")).ilike(query_wildcard)
            )

        stmt = stmt.order_by(Form.updated_at.desc())
        forms = list(db.execute(stmt).scalars().all())
        if not forms:
            return []

        results: List[FormResponse] = []
        for f in forms:
            ver = FormService.get_active_or_latest_version(db, f)
            q_count = db.execute(
                select(func.count(Field.id)).where(Field.form_version_id == ver.id)
            ).scalar() or 0
            results.append(
                FormResponse(
                    id=f.id,
                    title=f.title,
                    description=f.description,
                    status=f.status,
                    owner_id=f.owner_id,
                    is_active=f.is_active,
                    created_at=f.created_at,
                    updated_at=f.updated_at,
                    current_version_number=ver.version_number,
                    version_number=ver.version_number,
                    questions_count=q_count
                )
            )
        return results

    # -------------------------------------------------------------------------
    # Read-Only Version Details API (GET /forms/{id}/versions/{v})
    # -------------------------------------------------------------------------
    @staticmethod
    def get_version_detail(
        db: Session,
        form_id: Union[str, uuid.UUID],
        version_id_or_number: Union[str, uuid.UUID, int]
    ) -> FormVersionDetailResponse:
        """
        Fetch full read-only snapshot of a specific form version including questions and rules.
        """
        form = FormService.get_form_or_404(db, form_id)

        # Check if query by UUID or version integer
        is_uuid = False
        ver_uuid = None
        if isinstance(version_id_or_number, uuid.UUID):
            is_uuid = True
            ver_uuid = version_id_or_number
        elif isinstance(version_id_or_number, str):
            try:
                ver_uuid = uuid.UUID(version_id_or_number)
                is_uuid = True
            except ValueError:
                is_uuid = False

        if is_uuid:
            stmt = select(FormVersion).where(
                and_(FormVersion.form_id == form.id, FormVersion.id == ver_uuid)
            )
        else:
            try:
                ver_num = int(version_id_or_number)
                stmt = select(FormVersion).where(
                    and_(FormVersion.form_id == form.id, FormVersion.version_number == ver_num)
                )
            except ValueError:
                raise HTTPException(status_code=404, detail="Invalid version identifier.")

        version = db.execute(stmt).scalars().first()
        if not version:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Version snapshot '{version_id_or_number}' not found for form '{form.title}'."
            )

        fields_stmt = (
            select(Field)
            .where(Field.form_version_id == version.id)
            .options(selectinload(Field.options))
            .order_by(Field.order_index.asc())
        )
        fields = list(db.execute(fields_stmt).scalars().all())

        rules_stmt = select(ConditionalRule).where(ConditionalRule.form_version_id == version.id)
        rules = list(db.execute(rules_stmt).scalars().all())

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
            fields=[
                FieldResponse(
                    id=f.id,
                    form_version_id=f.form_version_id,
                    name=f.name,
                    label=f.label,
                    field_type=f.field_type,
                    placeholder=f.placeholder,
                    help_text=f.help_text,
                    is_required=f.is_required,
                    is_hidden=f.is_hidden,
                    display_order=f.order_index,
                    validation_config=f.validation_config or {},
                    options=sorted(f.options, key=lambda opt: opt.order_index)
                )
                for f in fields
            ],
            conditional_rules=[
                ConditionalRuleResponse(
                    id=r.id,
                    name=r.name,
                    trigger_field_id=r.trigger_field_id,
                    operator=r.operator,
                    comparison_value=r.comparison_value,
                    target_field_id=r.target_field_id,
                    action=r.action
                )
                for r in rules
            ]
        )

    # -------------------------------------------------------------------------
    # Generate Public Shareable Form Link (POST /forms/{id}/generate-link)
    # -------------------------------------------------------------------------
    @staticmethod
    def generate_shareable_link(
        db: Session,
        form_id: Union[str, uuid.UUID]
    ) -> GenerateLinkResponse:
        """
        Verify the form is published (not draft or archived), ensure a unique shareable_slug
        exists on the active FormVersion, and return the shareable slug & public URL.
        """
        form = FormService.get_form_or_404(db, form_id)

        if form.status.lower() == "archived":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot generate shareable link for an archived form."
            )
        if form.status.lower() != "published":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Form must be published before generating a public shareable link (current status: '{form.status}')."
            )

        # Locate the active published version
        stmt = (
            select(FormVersion)
            .where(and_(FormVersion.form_id == form.id, FormVersion.is_active.is_(True), FormVersion.is_published.is_(True)))
            .order_by(FormVersion.version_number.desc())
        )
        active_ver = db.execute(stmt).scalars().first()
        if not active_ver:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No active published version snapshot found for this form."
            )

        if not active_ver.shareable_slug:
            active_ver.shareable_slug = uuid.uuid4().hex[:12]
            db.commit()
            db.refresh(active_ver)

        return GenerateLinkResponse(
            form_id=form.id,
            version_id=active_ver.id,
            version_number=active_ver.version_number,
            shareable_slug=active_ver.shareable_slug,
            public_url=f"/app?public={active_ver.shareable_slug}"
        )

    # -------------------------------------------------------------------------
    # Public Form Retrieval (GET /public/forms/{slug})
    # -------------------------------------------------------------------------
    @staticmethod
    def _resolve_published_version_by_slug(db: Session, slug: str) -> Tuple[Form, FormVersion]:
        """
        Shared helper resolving a public shareable slug (or UUID) to its active published Form & FormVersion.
        Raises 404 if invalid, 410 if archived, or 403 if still in draft.
        """
        slug_clean = slug.strip()
        version = None
        try:
            ver_uuid = uuid.UUID(slug_clean)
            version = db.get(FormVersion, ver_uuid)
            if not version:
                form_obj = db.get(Form, ver_uuid)
                if form_obj and form_obj.status.lower() == "published":
                    stmt_active = (
                        select(FormVersion)
                        .where(and_(FormVersion.form_id == form_obj.id, FormVersion.is_active.is_(True), FormVersion.is_published.is_(True)))
                        .order_by(FormVersion.version_number.desc())
                    )
                    version = db.execute(stmt_active).scalars().first()
        except (ValueError, AttributeError):
            pass

        if not version:
            stmt = select(FormVersion).where(FormVersion.shareable_slug == slug_clean)
            version = db.execute(stmt).scalars().first()

        if not version:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Form not found: the public link '{slug_clean}' is invalid or does not exist."
            )

        form = db.get(Form, version.form_id)
        if not form or not form.is_active or form.status.lower() == "archived" or version.status.lower() == "archived":
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="This form has been archived and is no longer accepting submissions."
            )

        if form.status.lower() == "published" and not version.is_active:
            stmt_active = (
                select(FormVersion)
                .where(and_(FormVersion.form_id == form.id, FormVersion.is_active.is_(True), FormVersion.is_published.is_(True)))
                .order_by(FormVersion.version_number.desc())
            )
            active_ver = db.execute(stmt_active).scalars().first()
            if active_ver:
                version = active_ver

        if not version.is_published:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This form is currently in draft status and not yet open for public submissions."
            )

        return form, version

    @staticmethod
    def _generate_unique_response_id(db: Session) -> str:
        """Generate a unique human-readable tracking code (e.g. RESP-A82K91)."""
        resp_code = f"RESP-{uuid.uuid4().hex[:6].upper()}"
        while db.query(Submission).filter(Submission.response_id == resp_code).first() is not None:
            resp_code = f"RESP-{uuid.uuid4().hex[:6].upper()}"
        return resp_code

    @staticmethod
    def get_public_form_by_slug(db: Session, slug: str) -> PublicFormResponse:
        """
        Public unauthenticated retrieval: looks up FormVersion by shareable_slug.
        Validates availability (404 for missing/invalid, 410 for archived, 403 for unpublished).
        Returns ONLY sanitized public fields with ZERO admin/owner metadata.
        """
        _, version = FormService._resolve_published_version_by_slug(db, slug)

        # Load fields and options
        fields_stmt = (
            select(Field)
            .where(Field.form_version_id == version.id)
            .options(selectinload(Field.options))
            .order_by(Field.order_index.asc())
        )
        fields = list(db.execute(fields_stmt).scalars().all())

        # Load conditional rules
        rules_stmt = select(ConditionalRule).where(ConditionalRule.form_version_id == version.id)
        rules = list(db.execute(rules_stmt).scalars().all())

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
                            label=opt.label,
                            value=opt.value,
                            order_index=opt.order_index,
                            is_default=opt.is_default
                        )
                        for opt in sorted(f.options, key=lambda o: o.order_index)
                    ]
                )
                for f in fields
            ],
            conditional_rules=[
                PublicRule(
                    trigger_field_id=r.trigger_field_id,
                    operator=r.operator,
                    comparison_value=r.comparison_value,
                    target_field_id=r.target_field_id,
                    action=r.action
                )
                for r in rules
            ]
        )

    # -------------------------------------------------------------------------
    # Start Session Tracking (POST /public/forms/{slug}/start)
    # -------------------------------------------------------------------------
    @staticmethod
    def start_public_session(
        db: Session,
        slug: str,
        respondent_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        submitted_by_id: Optional[uuid.UUID] = None
    ) -> PublicStartResponse:
        """
        Records when a respondent opens a public form, creating an `incomplete`
        submission record with `started_at = now()` for accurate completion rate metrics.
        """
        _, version = FormService._resolve_published_version_by_slug(db, slug)
        now = datetime.now(timezone.utc)
        resp_code = FormService._generate_unique_response_id(db)

        submission = Submission(
            form_version_id=version.id,
            submitted_by_id=submitted_by_id,
            status="incomplete",
            response_id=resp_code,
            respondent_ip=respondent_ip,
            user_agent=user_agent,
            started_at=now,
            submitted_at=None
        )
        db.add(submission)
        db.commit()
        db.refresh(submission)

        return PublicStartResponse(
            session_id=submission.id,
            submission_token=str(submission.id),
            version_id=version.id,
            status=submission.status,
            started_at=submission.started_at or now
        )

    # -------------------------------------------------------------------------
    # Public Form Submission (POST /public/forms/{slug}/submit)
    # -------------------------------------------------------------------------
    @staticmethod
    def submit_public_response(
        db: Session,
        slug: str,
        submission_in: PublicSubmissionCreate,
        respondent_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        submitted_by_id: Optional[uuid.UUID] = None
    ) -> PublicSubmissionResponse:
        """
        Validates form availability and mandatory question requirements,
        then creates or completes real records in PostgreSQL `submissions` and `response_values`.
        """
        form, version = FormService._resolve_published_version_by_slug(db, slug)

        # Retrieve all fields for this form version with options
        fields_stmt = (
            select(Field)
            .where(Field.form_version_id == version.id)
            .options(selectinload(Field.options))
            .order_by(Field.order_index.asc())
        )
        fields_list = list(db.execute(fields_stmt).scalars().all())
        fields_map = {f.id: f for f in fields_list}

        # Retrieve all conditional rules for this form version
        rules_stmt = select(ConditionalRule).where(ConditionalRule.form_version_id == version.id)
        rules_list = list(db.execute(rules_stmt).scalars().all())

        # Index submitted responses by field_id
        submitted_values = {item.field_id: item.value for item in submission_in.responses}

        # 1. Evaluate conditional engine to compute dynamic visibility and requirement
        visibility_map, required_map = compute_form_state(
            rules=rules_list,
            fields=fields_list,
            submitted_values=submitted_values
        )

        # 2. Server-side validation for every field
        errors: Dict[str, str] = {}
        for f in fields_list:
            fid = f.id
            is_vis = visibility_map.get(fid, not f.is_hidden)
            is_req = required_map.get(fid, f.is_required)
            val = submitted_values.get(fid)

            field_err = validate_field_value(
                field=f,
                value=val,
                is_required=is_req,
                is_visible=is_vis
            )
            if field_err:
                errors[str(fid)] = field_err

        # 3. If any validation or conditional errors occur, reject with structured HTTP 422
        if errors:
            missing_labels = [
                f.label for f in fields_list
                if str(f.id) in errors and "required" in errors[str(f.id)].lower()
            ]
            detail_msg = (
                f"Please provide answers for required questions: {', '.join(missing_labels)}"
                if missing_labels
                else "Validation failed for one or more fields."
            )
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                content={
                    "errors": errors,
                    "detail": detail_msg
                }
            )

        now = datetime.now(timezone.utc)

        # Check if completing an existing started session
        target_session_id = submission_in.session_id
        if not target_session_id and submission_in.submission_token:
            try:
                target_session_id = uuid.UUID(str(submission_in.submission_token).strip())
            except ValueError:
                target_session_id = None

        submission = None
        if target_session_id:
            existing_sub = db.get(Submission, target_session_id)
            if existing_sub and existing_sub.status in ("incomplete", "started", "in_progress"):
                existing_ver = db.get(FormVersion, existing_sub.form_version_id)
                if existing_ver and existing_ver.form_id == form.id:
                    submission = existing_sub

        if submission:
            submission.form_version_id = version.id
            submission.status = "submitted"
            submission.submitted_at = now
            if submitted_by_id:
                submission.submitted_by_id = submitted_by_id
            if respondent_ip:
                submission.respondent_ip = respondent_ip
            if user_agent:
                submission.user_agent = user_agent
            if not submission.response_id:
                submission.response_id = FormService._generate_unique_response_id(db)
            if submission_in.completion_time_seconds is not None:
                submission.completion_time_seconds = submission_in.completion_time_seconds
            elif submission.started_at:
                started_utc = submission.started_at
                if started_utc.tzinfo is None:
                    started_utc = started_utc.replace(tzinfo=timezone.utc)
                submission.completion_time_seconds = max(0, int((now - started_utc).total_seconds()))
        else:
            resp_code = FormService._generate_unique_response_id(db)
            inferred_start = (
                now - timedelta(seconds=submission_in.completion_time_seconds)
                if submission_in.completion_time_seconds is not None
                else now
            )
            submission = Submission(
                form_version_id=version.id,
                submitted_by_id=submitted_by_id,
                status="submitted",
                response_id=resp_code,
                respondent_ip=respondent_ip,
                user_agent=user_agent,
                started_at=inferred_start,
                completion_time_seconds=submission_in.completion_time_seconds,
                submitted_at=now
            )
            db.add(submission)

        db.flush()

        # Persist granular field response values (only for visible fields)
        for item in submission_in.responses:
            if item.field_id not in fields_map:
                continue
            if not visibility_map.get(item.field_id, True):
                continue
            val = item.value
            if val is None or (isinstance(val, str) and not val.strip()):
                continue

            # If this is a file upload response, associate submission_id on uploaded_files
            if isinstance(val, str) and ("uploads/" in val or "_" in val):
                stored_key = val.replace("uploads/", "").strip()
                up_file = db.query(UploadedFile).filter(
                    (UploadedFile.stored_name == stored_key) | (UploadedFile.file_path == val)
                ).first()
                if up_file:
                    up_file.submission_id = submission.id
                    if not up_file.form_id:
                        up_file.form_id = form.id

            rv = ResponseValue(
                submission_id=submission.id,
                field_id=item.field_id
            )
            if isinstance(val, (int, float)):
                rv.value_number = Decimal(str(val))
                rv.value_text = str(val)
            elif isinstance(val, (list, dict)):
                rv.value_json = val
                import json
                rv.value_text = json.dumps(val)
            else:
                rv.value_text = str(val) if val is not None else None

            db.add(rv)

        db.commit()
        db.refresh(submission)

        return PublicSubmissionResponse(
            submission_id=submission.id,
            response_id=submission.response_id or "",
            status=submission.status,
            submitted_at=submission.submitted_at or now,
            completion_time_seconds=submission.completion_time_seconds,
            message="Form submitted successfully"
        )

    def get_form_submissions(
        self,
        db: Session,
        form_id: uuid.UUID,
        current_user: Optional[Any] = None
    ) -> FormSubmissionsListResponse:
        """
        Fetch all completed respondent submissions for a form across all published versions.
        Used by the Admin Response Viewer.
        """
        form = db.get(Form, form_id)
        if not form:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Form with ID '{form_id}' not found."
            )

        if current_user and form.created_by != current_user.id and not getattr(current_user, "is_superuser", False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to view submissions for this form."
            )

        # Get all versions for this form
        versions = db.query(FormVersion).filter(FormVersion.form_id == form.id).all()
        version_map = {v.id: v for v in versions}

        # Get all fields for these versions
        fields_stmt = (
            select(Field)
            .where(Field.form_version_id.in_([v.id for v in versions]))
            .order_by(Field.order_index.asc())
        )
        all_fields = list(db.execute(fields_stmt).scalars().all())
        field_map = {f.id: f for f in all_fields}

        # Query completed submissions for this form's versions
        subs = (
            db.query(Submission)
            .filter(
                and_(
                    Submission.form_version_id.in_([v.id for v in versions]),
                    Submission.status == "submitted"
                )
            )
            .order_by(Submission.submitted_at.desc())
            .all()
        )

        sub_items = []
        durations = []

        # Preload uploaded files mapped by submission_id and stored_name
        up_files = db.query(UploadedFile).filter(
            (UploadedFile.form_id == form.id) | (UploadedFile.submission_id.in_([s.id for s in subs]))
        ).all()
        file_by_name = {f.stored_name: f for f in up_files}
        file_by_path = {f.file_path: f for f in up_files}

        for sub in subs:
            if sub.completion_time_seconds is not None:
                durations.append(sub.completion_time_seconds)

            ver = version_map.get(sub.form_version_id)
            ver_num = ver.version_number if ver else 1

            rv_stmt = select(ResponseValue).where(ResponseValue.submission_id == sub.id)
            rv_list = list(db.execute(rv_stmt).scalars().all())

            field_answers = []
            for rv in rv_list:
                f_obj = field_map.get(rv.field_id)
                f_label = f_obj.label if f_obj else f"Field {str(rv.field_id)[:6]}"
                f_type = f_obj.field_type if f_obj else "text"

                val: Any = rv.value_text
                if rv.value_json is not None:
                    val = rv.value_json
                elif rv.value_number is not None:
                    val = float(rv.value_number)

                # Check if this answer is a file upload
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

            resp_id_display = sub.response_id or f"RESP-{str(sub.id)[:6].upper()}"
            sub_items.append(
                SubmissionDetailItem(
                    submission_id=sub.id,
                    response_id=resp_id_display,
                    version_id=sub.form_version_id,
                    version_number=ver_num,
                    status=sub.status,
                    submitted_at=sub.submitted_at,
                    completion_time_seconds=sub.completion_time_seconds,
                    respondent_ip=sub.respondent_ip,
                    responses=field_answers
                )
            )

        avg_duration = round(sum(durations) / len(durations), 1) if durations else None

        return FormSubmissionsListResponse(
            form_id=form.id,
            form_title=form.title,
            total_submissions=len(sub_items),
            average_completion_time_seconds=avg_duration,
            submissions=sub_items
        )


# Singleton service instance
form_service = FormService()
