"""
Server-Side Field Validation Engine.

Enforces field-level validation rules based on field_type, PostgreSQL JSONB validation_config,
visibility states, and mandatory/conditional requirement constraints.
"""
import re
from datetime import datetime
from typing import Any, Dict, Optional


EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")


def validate_field_value(
    field: Any,
    value: Any,
    is_required: bool,
    is_visible: bool
) -> Optional[str]:
    """
    Validates a submitted answer for a field against its type, constraints, and visibility.
    Returns error string if invalid, or None if valid.
    """
    # 1. Hidden Field Validation: Hidden fields must NOT contain values
    if not is_visible:
        if value is not None and value != "" and value != [] and value != {}:
            return "Field is hidden and cannot accept values."
        return None

    # 2. Required Field Validation: Visible required fields must not be empty
    is_empty = (
        value is None
        or (isinstance(value, str) and not value.strip())
        or (isinstance(value, (list, tuple, set, dict)) and len(value) == 0)
    )

    if is_required and is_empty:
        return "This field is required."

    # If value is empty and not required, it's valid
    if is_empty:
        return None

    # 3. Field Type and Validation Config Constraints
    ftype = getattr(field, "field_type", "").lower()
    vc: Dict[str, Any] = getattr(field, "validation_config", {}) or {}

    # 3.1 Text / Textarea
    if ftype in ("text", "textarea"):
        str_val = str(value).strip()
        min_len = vc.get("min_length", vc.get("min"))
        max_len = vc.get("max_length", vc.get("max"))

        if min_len is not None:
            try:
                min_len_int = int(min_len)
                if len(str_val) < min_len_int:
                    return f"Must be at least {min_len_int} characters."
            except (ValueError, TypeError):
                pass

        if max_len is not None:
            try:
                max_len_int = int(max_len)
                if len(str_val) > max_len_int:
                    return f"Must not exceed {max_len_int} characters."
            except (ValueError, TypeError):
                pass

    # 3.2 Number
    elif ftype == "number":
        try:
            num_val = float(value)
        except (ValueError, TypeError):
            return "Must be a valid number."

        min_val = vc.get("min_value", vc.get("min"))
        max_val = vc.get("max_value", vc.get("max"))

        if min_val is not None:
            try:
                min_num = float(min_val)
                if num_val < min_num:
                    return f"Value must be at least {min_num}."
            except (ValueError, TypeError):
                pass

        if max_val is not None:
            try:
                max_num = float(max_val)
                if num_val > max_num:
                    return f"Value must not exceed {max_num}."
            except (ValueError, TypeError):
                pass

    # 3.3 Email
    elif ftype == "email":
        str_val = str(value).strip()
        if not EMAIL_REGEX.match(str_val):
            return "Invalid email format."

    # 3.4 Date (YYYY-MM-DD)
    elif ftype == "date":
        str_val = str(value).strip()
        try:
            dt_val = datetime.strptime(str_val, "%Y-%m-%d").date()
        except ValueError:
            return "Invalid date format. Expected YYYY-MM-DD."

        min_date_str = vc.get("min_date")
        if min_date_str:
            try:
                min_dt = datetime.strptime(str(min_date_str).strip(), "%Y-%m-%d").date()
                if dt_val < min_dt:
                    return f"Date must be on or after {min_date_str}."
            except ValueError:
                pass

        max_date_str = vc.get("max_date")
        if max_date_str:
            try:
                max_dt = datetime.strptime(str(max_date_str).strip(), "%Y-%m-%d").date()
                if dt_val > max_dt:
                    return f"Date must be on or before {max_date_str}."
            except ValueError:
                pass

    # 3.5 Dropdown / Radio
    elif ftype in ("dropdown", "radio"):
        options = getattr(field, "options", [])
        if options:
            valid_opts = {
                str(opt.value).strip().lower()
                for opt in options
            } | {
                str(opt.label).strip().lower()
                for opt in options
            }
            if str(value).strip().lower() not in valid_opts:
                return "Selected option is invalid."

    # 3.6 Multi-Checkbox / Checkbox
    elif ftype in ("multi_checkbox", "checkbox"):
        options = getattr(field, "options", [])
        if options:
            valid_opts = {
                str(opt.value).strip().lower()
                for opt in options
            } | {
                str(opt.label).strip().lower()
                for opt in options
            }
            items = value if isinstance(value, list) else [value]
            for item in items:
                if str(item).strip().lower() not in valid_opts:
                    return "One or more selected options are invalid."
        else:
            # Boolean checkbox
            if isinstance(value, bool):
                pass
            elif str(value).lower() not in ("true", "false", "1", "0"):
                return "Invalid boolean value."

    # 3.7 File Upload
    elif ftype == "file_upload":
        filename = ""
        if isinstance(value, dict):
            filename = str(value.get("filename") or value.get("name") or "")
        elif isinstance(value, str):
            filename = value.strip()

        if not filename:
            return "File upload payload cannot be empty."

        raw_allowed = vc.get("allowed_extensions", vc.get("allowed_types"))
        if raw_allowed:
            if isinstance(raw_allowed, str):
                allowed_exts = {ext.strip().lstrip(".").lower() for ext in raw_allowed.split(",") if ext.strip()}
            elif isinstance(raw_allowed, (list, tuple, set)):
                allowed_exts = {str(ext).strip().lstrip(".").lower() for ext in raw_allowed}
            else:
                allowed_exts = set()

            if allowed_exts:
                file_ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
                if file_ext not in allowed_exts:
                    return f"File extension '.{file_ext}' is not allowed. Allowed types: {', '.join(sorted(allowed_exts))}."

    # 3.8 Rating
    elif ftype == "rating":
        try:
            r_val = int(value)
        except (ValueError, TypeError):
            return "Rating must be a valid integer."

        min_r = int(vc.get("min_rating", vc.get("min", 1)))
        max_r = int(vc.get("max_rating", vc.get("max", 5)))

        if not (min_r <= r_val <= max_r):
            return f"Rating must be between {min_r} and {max_r}."

    return None
