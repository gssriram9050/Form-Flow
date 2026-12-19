"""
Async Neon PostgreSQL adapter (asyncpg) and typed row projections.

Provides a clean drop-in interface (`fetch_one`, `fetch_all`, `execute`, `batch`)
with single-pass `?` -> `$1..$N` translation, PgBouncer `statement_cache_size=0`,
and native `TIMESTAMPTZ` / `BOOLEAN` / `TEXT[]` handling.
"""
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg


def sanitize_postgres_dsn(dsn: str) -> str:
    """Strip unsupported DSN query parameters like `channel_binding` for asyncpg."""
    raw = (dsn or "").strip()
    if not raw:
        return raw
    parts = urlsplit(raw)
    if not parts.query:
        return raw
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() != "channel_binding"
    ]
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(filtered_q), parts.fragment)
    )


def translate_qmarks(sql: str) -> str:
    """
    Convert unquoted SQL `?` placeholders into `$1, $2, ...` in a single pass.
    Preserves `?` inside single-quoted string literals, double-quoted identifiers,
    `--` line comments, and `/* ... */` block comments.
    """
    if "?" not in sql:
        return sql

    out: List[str] = []
    idx = 1
    i = 0
    n = len(sql)
    in_single = False
    in_double = False
    in_line_comment = False
    in_block_comment = False

    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""

        if in_line_comment:
            out.append(ch)
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue

        if in_block_comment:
            out.append(ch)
            if ch == "*" and nxt == "/":
                out.append("/")
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue

        if in_single:
            out.append(ch)
            if ch == "'":
                if nxt == "'":
                    out.append("'")
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if in_double:
            out.append(ch)
            if ch == '"':
                if nxt == '"':
                    out.append('"')
                    i += 2
                    continue
                in_double = False
            i += 1
            continue

        if ch == "-" and nxt == "-":
            out.append("--")
            in_line_comment = True
            i += 2
            continue

        if ch == "/" and nxt == "*":
            out.append("/*")
            in_block_comment = True
            i += 2
            continue

        if ch == "'":
            out.append(ch)
            in_single = True
            i += 1
            continue

        if ch == '"':
            out.append(ch)
            in_double = True
            i += 1
            continue

        if ch == "?":
            out.append(f"${idx}")
            idx += 1
            i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def _clean_param(value: Any) -> Any:
    """Normalize Python arguments to asyncpg-compatible PostgreSQL types."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        return [
            str(item) if isinstance(item, uuid.UUID) else item
            for item in value
        ]
    return value


def utcnow() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def utcnow_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return utcnow().isoformat()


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


def string_array_param(values: Iterable[Any]) -> List[str]:
    """Encode an iterable of IDs/strings as list[str] for PostgreSQL `= ANY($N)`."""
    return [str(v) for v in values]


async def create_postgres_pool(dsn: str) -> asyncpg.Pool:
    """Create an asyncpg connection pool configured for Neon PgBouncer transaction pooling."""
    clean_dsn = sanitize_postgres_dsn(dsn)
    if not clean_dsn:
        raise RuntimeError("DATABASE_URL is not configured.")
    return await asyncpg.create_pool(
        clean_dsn,
        min_size=1,
        max_size=10,
        statement_cache_size=0,
    )


class PostgresDatabase:
    """Async adapter wrapping an asyncpg.Pool with `fetch_one`, `fetch_all`, `execute`, and `batch`."""

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def fetch_one(self, sql: str, *params: Any) -> Optional[Dict[str, Any]]:
        pg_sql = translate_qmarks(sql)
        cleaned = [_clean_param(p) for p in params]
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(pg_sql, *cleaned)
            return dict(row) if row is not None else None

    async def fetch_all(self, sql: str, *params: Any) -> List[Dict[str, Any]]:
        pg_sql = translate_qmarks(sql)
        cleaned = [_clean_param(p) for p in params]
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(pg_sql, *cleaned)
            return [dict(r) for r in rows]

    async def execute(self, sql: str, *params: Any) -> Any:
        pg_sql = translate_qmarks(sql)
        cleaned = [_clean_param(p) for p in params]
        async with self._pool.acquire() as conn:
            return await conn.execute(pg_sql, *cleaned)

    async def batch(self, statements: List[Tuple[str, Tuple[Any, ...]]]) -> List[Any]:
        if not statements:
            return []
        results: List[Any] = []
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                for sql, params in statements:
                    pg_sql = translate_qmarks(sql)
                    cleaned = [_clean_param(p) for p in params]
                    results.append(await conn.execute(pg_sql, *cleaned))
        return results


def user_from_row(row: Dict[str, Any]) -> SimpleNamespace:
    is_admin = to_bool(row.get("is_admin", False))
    return SimpleNamespace(
        id=parse_uuid(row["id"]),
        email=row["email"],
        hashed_password=row.get("hashed_password"),
        full_name=row.get("full_name"),
        google_sub=row.get("google_sub"),
        avatar_url=row.get("avatar_url"),
        auth_provider=row.get("auth_provider") or "email",
        email_verified=to_bool(row.get("email_verified", True)),
        session_version=int(row.get("session_version") or 1),
        is_active=to_bool(row.get("is_active", True)),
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
        is_active=to_bool(row.get("is_active", True)),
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
        is_published=to_bool(row.get("is_published", False)),
        is_active=to_bool(row.get("is_active", False)),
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
        is_default=to_bool(row.get("is_default", False)),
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
        is_required=to_bool(row.get("is_required", False)),
        is_hidden=to_bool(row.get("is_hidden", False)),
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
        is_archived=to_bool(row.get("is_archived", False)),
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
