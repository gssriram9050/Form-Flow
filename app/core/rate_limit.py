"""D1-backed rate limiting helper."""
from datetime import datetime, timezone
from typing import Tuple
from fastapi import Request

from app.db.d1 import D1Database, parse_dt, utcnow_iso


def get_client_ip(request: Request) -> str:
    """Extract client IP safely across Cloudflare Workers and local dev."""
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip and cf_ip.strip():
        return cf_ip.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and forwarded.strip():
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


async def check_rate_limit(
    db: D1Database,
    key: str,
    limit: int,
    window_seconds: int,
) -> Tuple[bool, int]:
    """
    Fixed-window durable counter in D1 `rate_limits`.
    Returns (allowed, retry_after_seconds).
    """
    now = datetime.now(timezone.utc)
    now_iso = utcnow_iso()
    row = await db.fetch_one(
        "SELECT count, window_start FROM rate_limits WHERE key = ? LIMIT 1",
        key,
    )

    if row:
        window_start = parse_dt(row.get("window_start"))
        current_count = int(row.get("count") or 0)
        if window_start is not None:
            elapsed = (now - window_start).total_seconds()
            if elapsed < window_seconds:
                if current_count >= limit:
                    retry_after = max(1, int(window_seconds - elapsed))
                    return False, retry_after
                await db.execute(
                    "UPDATE rate_limits SET count = count + 1, updated_at = ? WHERE key = ?",
                    now_iso,
                    key,
                )
                return True, 0

    await db.execute(
        """
        INSERT INTO rate_limits (key, count, window_start, updated_at)
        VALUES (?, 1, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            count = 1,
            window_start = excluded.window_start,
            updated_at = excluded.updated_at
        """,
        key,
        now_iso,
        now_iso,
    )
    return True, 0
