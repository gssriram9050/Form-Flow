"""
Async Cloudflare D1 SQLite adapter and typed row projections.

Translates D1 JS proxy rows and parameter values cleanly into native Python
types matching FormFlow's Pydantic schemas and service logic.
"""
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional, Tuple


def _to_py(value: Any) -> Any:
    """Recursively convert Pyodide JS proxies / nullish values into native Python types."""
    if value is None:
        return None
    type_name = type(value).__name__
    if type_name in ("JsNull", "JsUndefined"):
        return None
    if hasattr(value, "to_py"):
        value = value.to_py()
    if isinstance(value, list):
        return [_to_py(item) for item in value]
    if isinstance(value, dict):
        return {k: _to_py(v) for k, v in value.items()}
    return value


def _clean_param(value: Any) -> Any:
    """Convert Python parameter values to D1-compatible primitives (never undefined)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        dt = value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return value


def utcnow_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def parse_uuid(val: Any) -> Optional[uuid.UUID]:
    if val is None or val == "":
        return None
    if isinstance(val, uuid.UUID):
        return val
    return uuid.UUID(str(val))


def parse_dt(val: Any) -> Optional[datetime]:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_json(val: Any, default: Any = None) -> Any:
    if val is None or val == "":
        return default
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(str(val))
    except (ValueError, TypeError):
        return default


def to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes")
    return bool(val)


def json_array_param(values: Iterable[Any]) -> str:
    """Encode an iterable of IDs/strings as a single JSON array string for D1 json_each(?)."""
    return json.dumps([str(v) for v in values])


class D1Database:
    """Lightweight async wrapper around Cloudflare D1 binding (`env.DB`)."""

    def __init__(self, raw_db: Any):
        self._raw = raw_db

    def _prepare(self, sql: str, params: Tuple[Any, ...]) -> Any:
        stmt = self._raw.prepare(sql)
        if params:
            cleaned = [_clean_param(p) for p in params]
            stmt = stmt.bind(*cleaned)
        return stmt

    async def fetch_one(self, sql: str, *params: Any) -> Optional[Dict[str, Any]]:
        stmt = self._prepare(sql, params)
        row = await stmt.first()
        py_row = _to_py(row)
        return py_row if isinstance(py_row, dict) else None

    async def fetch_all(self, sql: str, *params: Any) -> List[Dict[str, Any]]:
        stmt = self._prepare(sql, params)
        res = await stmt.all()
        if res is None:
            return []
        results = getattr(res, "results", None)
        if results is None and isinstance(res, dict):
            results = res.get("results")
        py_rows = _to_py(results)
        return py_rows if isinstance(py_rows, list) else []

    async def execute(self, sql: str, *params: Any) -> Any:
        stmt = self._prepare(sql, params)
        res = await stmt.run()
        return _to_py(res)

    async def batch(self, statements: List[Tuple[str, Tuple[Any, ...]]]) -> List[Any]:
        if not statements:
            return []
        stmts = [self._prepare(sql, params) for sql, params in statements]
        res = await self._raw.batch(stmts)
        py_res = _to_py(res)
        return py_res if isinstance(py_res, list) else []


def user_from_row(row: Dict[str, Any]) -> SimpleNamespace:
    is_admin = to_bool(row.get("is_admin", 0))
    return SimpleNamespace(
        id=parse_uuid(row["id"]),
        email=row["email"],
        hashed_password=row.get("hashed_password"),
        full_name=row.get("full_name"),
        google_sub=row.get("google_sub"),
        avatar_url=row.get("avatar_url"),
        auth_provider=row.get("auth_provider") or "email",
        email_verified=to_bool(row.get("email_verified", 1)),
        session_version=int(row.get("session_version") or 1),
        is_active=to_bool(row.get("is_active", 1)),
        is_admin=is_admin,
        is_superuser=is_admin,
        last_login=parse_dt(row.get("last_login")),
        created_at=parse_dt(row.get("created_at")),
        updated_at=parse_dt(row.get("updated_at")),
    )


def form_from_row(row: Dict[str, Any]) -> SimpleNamespace:
    owner_uuid = parse_uuid(row.get("owner_id"))
    return SimpleNamespace(
        id=parse_uuid(row["id"]),
        title=row["title"],
        description=row.get("description"),
        owner_id=owner_uuid,
        created_by=owner_uuid,
        status=row["status"],
        is_active=to_bool(row.get("is_active", 1)),
        retention_days=row.get("retention_days") if row.get("retention_days") is not None else 90,
        created_at=parse_dt(row.get("created_at")),
        updated_at=parse_dt(row.get("updated_at")),
    )


def version_from_row(row: Dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        id=parse_uuid(row["id"]),
        form_id=parse_uuid(row["form_id"]),
        version_number=int(row["version_number"]),
        title=row["title"],
        description=row.get("description"),
        status=row["status"],
        shareable_slug=row["shareable_slug"],
        is_published=to_bool(row.get("is_published", 0)),
        is_active=to_bool(row.get("is_active", 0)),
        published_at=parse_dt(row.get("published_at")),
        created_at=parse_dt(row.get("created_at")),
        updated_at=parse_dt(row.get("updated_at")),
    )


def option_from_row(row: Dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        id=parse_uuid(row["id"]),
        field_id=parse_uuid(row["field_id"]),
        label=row["label"],
        value=row["value"],
        order_index=int(row.get("order_index", 0)),
        is_default=to_bool(row.get("is_default", 0)),
    )


def field_from_row(row: Dict[str, Any], options: Optional[List[SimpleNamespace]] = None) -> SimpleNamespace:
    order_idx = int(row.get("order_index", 0))
    return SimpleNamespace(
        id=parse_uuid(row["id"]),
        form_version_id=parse_uuid(row["form_version_id"]),
        name=row["name"],
        label=row["label"],
        field_type=row["field_type"],
        placeholder=row.get("placeholder"),
        help_text=row.get("help_text"),
        is_required=to_bool(row.get("is_required", 0)),
        is_hidden=to_bool(row.get("is_hidden", 0)),
        order_index=order_idx,
        display_order=order_idx,
        validation_config=parse_json(row.get("validation_config"), {}) or {},
        options=options if options is not None else [],
        created_at=parse_dt(row.get("created_at")),
        updated_at=parse_dt(row.get("updated_at")),
    )


def rule_from_row(row: Dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        id=parse_uuid(row["id"]),
        form_version_id=parse_uuid(row["form_version_id"]),
        name=row.get("name"),
        trigger_field_id=parse_uuid(row["trigger_field_id"]),
        operator=row["operator"],
        comparison_value=row.get("comparison_value"),
        target_field_id=parse_uuid(row["target_field_id"]),
        action=row["action"],
        created_at=parse_dt(row.get("created_at")),
        updated_at=parse_dt(row.get("updated_at")),
    )


def submission_from_row(row: Dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        id=parse_uuid(row["id"]),
        form_version_id=parse_uuid(row["form_version_id"]),
        submitted_by_id=parse_uuid(row.get("submitted_by_id")),
        status=row["status"],
        respondent_ip=row.get("respondent_ip"),
        user_agent=row.get("user_agent"),
        started_at=parse_dt(row.get("started_at")),
        submitted_at=parse_dt(row.get("submitted_at")),
        completion_time_seconds=row.get("completion_time_seconds"),
        response_id=row.get("response_id"),
        is_archived=to_bool(row.get("is_archived", 0)),
        archived_at=parse_dt(row.get("archived_at")),
        created_at=parse_dt(row.get("created_at")),
        updated_at=parse_dt(row.get("updated_at")),
    )


def response_value_from_row(row: Dict[str, Any]) -> SimpleNamespace:
    val_num = row.get("value_number")
    return SimpleNamespace(
        id=parse_uuid(row["id"]),
        submission_id=parse_uuid(row["submission_id"]),
        field_id=parse_uuid(row["field_id"]),
        value_text=row.get("value_text"),
        value_number=float(val_num) if val_num is not None else None,
        value_json=parse_json(row.get("value_json"), None),
        created_at=parse_dt(row.get("created_at")),
        updated_at=parse_dt(row.get("updated_at")),
    )


def uploaded_file_from_row(row: Dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        id=parse_uuid(row["id"]),
        original_name=row["original_name"],
        stored_name=row["stored_name"],
        file_path=row["file_path"],
        file_size=int(row["file_size"]),
        mime_type=row.get("mime_type"),
        uploaded_at=parse_dt(row.get("uploaded_at")),
        uploaded_by_id=parse_uuid(row.get("uploaded_by_id")),
        form_id=parse_uuid(row.get("form_id")),
        submission_id=parse_uuid(row.get("submission_id")),
        created_at=parse_dt(row.get("created_at")),
        updated_at=parse_dt(row.get("updated_at")),
    )
