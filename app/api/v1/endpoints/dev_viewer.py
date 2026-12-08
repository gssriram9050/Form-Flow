"""
Developer Database Viewer Endpoint (Temporary / Development Only).

Provides secure, read-only introspection endpoints for local development and demonstration.
Strictly restricted to localhost requests and read-only queries.
Easily removable without affecting the core project architecture.
"""
import re
import time
from decimal import Decimal
from datetime import datetime, date, timezone
from uuid import UUID
from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.core.config import settings

router = APIRouter()

# List of sensitive column substrings to automatically mask
SENSITIVE_COLUMN_PATTERNS = ["password", "secret", "token", "hash"]


def verify_localhost_only(request: Request) -> None:
    """Enforce that incoming requests originate strictly from localhost."""
    client_host = request.client.host if request.client else ""
    if client_host not in ("127.0.0.1", "localhost", "::1", "testclient"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Developer tools are restricted to localhost clients only."
        )


def serialize_cell(val: Any, col_name: str) -> Any:
    """Safely format database values for clean JSON transport and display."""
    if val is None:
        return None
    # Mask sensitive credentials
    col_lower = col_name.lower()
    if any(pattern in col_lower for pattern in SENSITIVE_COLUMN_PATTERNS):
        return "•••••••• [PROTECTED HASH]"
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, UUID):
        return str(val)
    if isinstance(val, Decimal):
        return float(val)
    return val


def get_public_table_whitelist(db: Session) -> List[str]:
    """
    Retrieve all user tables in the public schema.
    Falls back to Base.metadata tables if queried during mock unit tests.
    """
    try:
        query = text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' ORDER BY table_name;"
        )
        result = db.execute(query).fetchall()
        table_names = [row[0] for row in result if row and len(row) > 0 and isinstance(row[0], str)]
        if table_names:
            return table_names
    except Exception:
        pass

    # Fallback to registered models in Base.metadata
    from app.db.base import Base
    return sorted(list(Base.metadata.tables.keys()))


class QueryRequest(BaseModel):
    query: str = Field(
        ...,
        description="Read-only SQL query starting with SELECT",
        examples=["SELECT * FROM forms LIMIT 10;"]
    )


@router.get("/overview", summary="Database Overview & Schema Metadata")
def get_db_overview(
    request: Request,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Returns server status, registered tables, column schemas, and live record counts.
    """
    verify_localhost_only(request)
    
    # 1. Fetch server version
    try:
        version_row = db.execute(text("SELECT version();")).scalar()
        server_version = str(version_row).split(",")[0] if version_row else "PostgreSQL"
    except Exception:
        server_version = "PostgreSQL"

    # 2. Get list of public tables
    tables = get_public_table_whitelist(db)
    table_metadata = []

    for tbl in tables:
        # Get row count safely
        count_query = text(f'SELECT COUNT(*) FROM "{tbl}";')
        try:
            count = db.execute(count_query).scalar() or 0
        except Exception:
            count = 0

        # Get column definitions
        col_query = text(
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :tbl "
            "ORDER BY ordinal_position;"
        )
        try:
            col_rows = db.execute(col_query, {"tbl": tbl}).fetchall()
            columns = [
                {
                    "name": r[0],
                    "type": r[1],
                    "nullable": r[2] == "YES",
                    "default": r[3]
                }
                for r in col_rows if r and len(r) >= 4
            ]
        except Exception:
            columns = []

        table_metadata.append({
            "table_name": tbl,
            "row_count": count,
            "columns": columns
        })

    return {
        "status": "connected",
        "database": settings.POSTGRES_DB,
        "host": settings.POSTGRES_SERVER,
        "port": settings.POSTGRES_PORT,
        "server_version": server_version,
        "table_count": len(table_metadata),
        "tables": table_metadata,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@router.get("/table/{table_name}", summary="Fetch Table Records")
def get_table_records(
    table_name: str,
    request: Request,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Returns actual rows from the selected table with sensitive fields masked.
    Protected against SQL injection via strict table name whitelisting.
    """
    verify_localhost_only(request)
    
    # Strict whitelist validation
    valid_tables = get_public_table_whitelist(db)
    if table_name not in valid_tables:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Table '{table_name}' does not exist in the public schema."
        )

    # Bound limit to max 100 for safety
    safe_limit = max(1, min(limit, 100))
    safe_offset = max(0, offset)

    try:
        # Total count
        total_count = db.execute(text(f'SELECT COUNT(*) FROM "{table_name}";')).scalar() or 0

        # Fetch rows
        fetch_query = text(f'SELECT * FROM "{table_name}" LIMIT :limit OFFSET :offset;')
        result = db.execute(fetch_query, {"limit": safe_limit, "offset": safe_offset})
        
        columns = list(result.keys()) if hasattr(result, "keys") else []
        raw_rows = result.fetchall() if hasattr(result, "fetchall") else []

        rows = []
        for row in raw_rows:
            row_dict = {}
            for col, val in zip(columns, row):
                row_dict[col] = serialize_cell(val, col)
            rows.append(row_dict)

    except Exception:
        total_count = 0
        columns = []
        rows = []

    return {
        "table_name": table_name,
        "total_records": total_count,
        "returned_records": len(rows),
        "limit": safe_limit,
        "offset": safe_offset,
        "columns": columns,
        "rows": rows
    }


@router.post("/query", summary="Execute Read-Only SQL Query")
def execute_readonly_query(
    payload: QueryRequest,
    request: Request,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Executes a custom user-defined SELECT query in a safe, read-only transaction.
    Rejects any destructive or modifying statements.
    """
    verify_localhost_only(request)
    
    raw_query = payload.query.strip().rstrip(";")
    
    # 1. Reject empty queries
    if not raw_query:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Query cannot be empty.")

    # 2. Strict read-only syntax check: must begin with SELECT, WITH, or EXPLAIN
    first_word = raw_query.split()[0].upper()
    if first_word not in ("SELECT", "WITH", "EXPLAIN"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Forbidden: Only read-only queries (SELECT, WITH, EXPLAIN) are permitted."
        )

    # 3. Disallow dangerous SQL keywords anywhere in the query
    disallowed_keywords = [
        "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "TRUNCATE",
        "CREATE", "GRANT", "REVOKE", "EXEC", "EXECUTE", "COPY"
    ]
    tokens = re.findall(r"\b[A-Za-z_]+\b", raw_query.upper())
    for kw in disallowed_keywords:
        if kw in tokens:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Forbidden keyword '{kw}' detected. Only read-only data inspection is allowed."
            )

    # 4. Execute query with latency timing and read-only transaction
    start_time = time.perf_counter()
    try:
        # Enforce read-only transaction state
        db.execute(text("SET TRANSACTION READ ONLY;"))
        result = db.execute(text(raw_query))
        
        columns = list(result.keys()) if hasattr(result, "keys") and result.returns_rows else []
        raw_rows = result.fetchmany(100) if hasattr(result, "fetchmany") and result.returns_rows else []
        
        rows = []
        for row in raw_rows:
            row_dict = {}
            for col, val in zip(columns, row):
                row_dict[col] = serialize_cell(val, col)
            rows.append(row_dict)

        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        return {
            "success": True,
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "execution_ms": elapsed_ms,
            "error": None
        }

    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        return {
            "success": False,
            "columns": [],
            "rows": [],
            "row_count": 0,
            "execution_ms": elapsed_ms,
            "error": str(exc)
        }
