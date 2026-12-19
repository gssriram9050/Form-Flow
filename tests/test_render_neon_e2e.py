"""End-to-end verification suite for the Render + Neon + Resend + Cloudflare Pages migration."""
import asyncio
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Dict, List, Tuple
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

os.environ.setdefault("APP_ENV", "testing")

from app.core.config import settings
from app.core.rate_limit import check_rate_limit
from app.core.storage import storage_delete_key
from app.db.postgres import PostgresDatabase, sanitize_postgres_dsn, translate_qmarks
from app.main import app

VALID_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc`\x00\x00\x00\x02\x00\x01"
    b"\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _extract_6digit_code(text: str) -> str:
    m = re.search(r"\b(\d{6})\b", text or "")
    assert m, f"Could not find 6-digit OTP in text: {text!r}"
    return m.group(1)


@pytest.fixture(scope="module")
def e2e_env(monkeypatch_module):
    """Boot FastAPI TestClient against real Neon DB/S3 while mocking outbound Resend & Google HTTP."""
    captured_emails: List[Dict[str, str]] = []
    created_emails: List[str] = []
    created_rate_keys: List[str] = []
    created_s3_keys: List[str] = []

    async def fake_send_resend_email(cfg, to_email, subject, html_body, text_body):
        captured_emails.append(
            {
                "to": to_email,
                "subject": subject,
                "html": html_body,
                "text": text_body,
            }
        )
        return 200, '{"id":"mock_email_id"}'

    monkeypatch_module.setattr(
        "app.services.email_service.send_resend_email", fake_send_resend_email
    )
    monkeypatch_module.setenv("GOOGLE_CLIENT_ID", "mock-google-client-id")
    monkeypatch_module.setenv("GOOGLE_CLIENT_SECRET", "mock-google-client-secret")
    monkeypatch_module.setenv("APP_BASE_URL", "http://testserver")
    monkeypatch_module.setenv("APP_FRONTEND_URL", "http://127.0.0.1:5500/app.html")
    monkeypatch_module.setenv("CORS_ALLOWED_ORIGINS", "http://127.0.0.1:5500")

    with TestClient(app) as client:
        try:
            yield {
                "client": client,
                "emails": captured_emails,
                "created_emails": created_emails,
                "created_rate_keys": created_rate_keys,
                "created_s3_keys": created_s3_keys,
                "monkeypatch": monkeypatch_module,
            }
        finally:
            # Clean up test records & S3 test objects on TestClient's active event loop
            async def _cleanup():
                pool = getattr(app.state, "db_pool", None)
                if pool is None:
                    return
                db = PostgresDatabase(pool)
                if created_emails:
                    rows = await db.fetch_all(
                        "SELECT id FROM users WHERE email = ANY(?)", created_emails
                    )
                    user_ids = [str(r["id"]) for r in rows]
                    if user_ids:
                        file_rows = await db.fetch_all(
                            "SELECT stored_name, file_path FROM uploaded_files WHERE uploaded_by_id = ANY(?) OR form_id IN (SELECT id FROM forms WHERE owner_id = ANY(?))",
                            user_ids,
                            user_ids,
                        )
                        for fr in file_rows:
                            created_s3_keys.append(f"uploads/{fr['stored_name']}")
                        await db.execute(
                            "DELETE FROM uploaded_files WHERE uploaded_by_id = ANY(?) OR form_id IN (SELECT id FROM forms WHERE owner_id = ANY(?))",
                            user_ids,
                            user_ids,
                        )
                        await db.execute("DELETE FROM forms WHERE owner_id = ANY(?)", user_ids)
                        await db.execute("DELETE FROM audit_logs WHERE user_id = ANY(?)", user_ids)
                        await db.execute(
                            "DELETE FROM otp_verifications WHERE email = ANY(?) OR email = ANY(?)",
                            created_emails,
                            user_ids,
                        )
                        await db.execute("DELETE FROM users WHERE id = ANY(?)", user_ids)
                await db.execute(
                    "DELETE FROM rate_limits WHERE key LIKE 'test_rl:%' OR key LIKE '%testserver%' OR key LIKE '%testclient%'"
                )
                if created_rate_keys:
                    await db.execute("DELETE FROM rate_limits WHERE key = ANY(?)", created_rate_keys)
                for s3_k in set(created_s3_keys):
                    await storage_delete_key(s3_k)

            client.portal.call(_cleanup)


@pytest.fixture(scope="module")
def monkeypatch_module():
    from _pytest.monkeypatch import MonkeyPatch

    mp = MonkeyPatch()
    yield mp
    mp.undo()


def test_sql_translator_and_dsn_sanitizer():
    raw_dsn = "postgresql://u:p@host.neon.tech/neondb?sslmode=require&channel_binding=require"
    clean = sanitize_postgres_dsn(raw_dsn)
    assert "channel_binding" not in clean
    assert "sslmode=require" in clean

    sql = "SELECT 'Are you ready?' AS q, \"col?\" FROM forms WHERE owner_id = ? AND status = ? -- ?\n/* ? */"
    translated = translate_qmarks(sql)
    assert translated == "SELECT 'Are you ready?' AS q, \"col?\" FROM forms WHERE owner_id = $1 AND status = $2 -- ?\n/* ? */"


def test_health_and_neon_db_probe(e2e_env):
    client = e2e_env["client"]
    r1 = client.get("/api/v1/health")
    assert r1.status_code == 200
    assert r1.json()["status"] == "healthy"

    r2 = client.get("/api/v1/health/db")
    assert r2.status_code == 200
    body = r2.json()
    assert body["status"] == "connected"
    assert body["database_type"] == "postgresql"
    assert body["details"]["engine"] == "Neon PostgreSQL"


def test_restricted_routes_and_cors_preflight(e2e_env):
    client = e2e_env["client"]
    for blocked in ("/docs", "/redoc", "/openapi.json", "/dev/overview"):
        resp = client.get(blocked, headers={"Accept": "text/html"})
        assert resp.status_code == 404

    api_404 = client.get("/api/v1/nonexistent-endpoint")
    assert api_404.status_code == 404
    assert api_404.json()["detail"] == "Not Found"

    # CORS allowed origin
    ok_cors = client.options(
        "/api/v1/forms",
        headers={
            "Origin": "http://127.0.0.1:5500",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert ok_cors.status_code == 204
    assert ok_cors.headers.get("access-control-allow-origin") == "http://127.0.0.1:5500"

    # CORS denied origin
    bad_cors = client.options(
        "/api/v1/forms",
        headers={
            "Origin": "https://unauthorized.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert bad_cors.status_code == 403


def test_auth_otp_reset_profile_avatar_and_google_exchange(e2e_env):
    client = e2e_env["client"]
    emails = e2e_env["emails"]
    suffix = uuid.uuid4().hex[:8]
    test_email = f"e2e_{suffix}@example.com"
    e2e_env["created_emails"].append(test_email)

    # 1. Direct /signup blocked without OTP
    r_direct = client.post(
        "/api/auth/signup",
        json={"email": test_email, "password": "Password123", "full_name": "Test User"},
    )
    assert r_direct.status_code == 400

    # 2. Request & verify signup OTP
    emails.clear()
    r_req = client.post(
        "/api/auth/signup/request-otp",
        json={"email": test_email, "password": "Password123", "full_name": "Initial User"},
    )
    assert r_req.status_code == 200
    assert len(emails) == 1
    otp_code = _extract_6digit_code(emails[0]["subject"])

    r_bad = client.post(
        "/api/auth/signup/verify-otp",
        json={"email": test_email, "otp_code": "000000"},
    )
    assert r_bad.status_code == 400

    r_ver = client.post(
        "/api/auth/signup/verify-otp",
        json={"email": test_email, "otp_code": otp_code},
    )
    assert r_ver.status_code == 200
    token1 = r_ver.json()["access_token"]
    assert r_ver.json()["user"]["full_name"] == "Initial User"

    # 3. Custom display name update
    r_prof = client.patch(
        "/api/auth/profile",
        headers={"Authorization": f"Bearer {token1}"},
        json={"full_name": "Sriram Verified"},
    )
    assert r_prof.status_code == 200
    assert r_prof.json()["user"]["full_name"] == "Sriram Verified"

    # 4. Custom avatar upload -> serve from Neon S3 -> delete
    r_bad_av = client.post(
        "/api/auth/avatar",
        headers={"Authorization": f"Bearer {token1}"},
        files={"file": ("bad.txt", b"not-an-image-payload", "text/plain")},
    )
    assert r_bad_av.status_code == 400

    r_av = client.post(
        "/api/auth/avatar",
        headers={"Authorization": f"Bearer {token1}"},
        files={"file": ("avatar.png", VALID_PNG_1X1, "image/png")},
    )
    assert r_av.status_code == 200
    avatar_url = r_av.json()["avatar_url"]
    assert avatar_url.startswith("/api/auth/avatar/")
    avatar_key = avatar_url.rsplit("/", 1)[-1]
    e2e_env["created_s3_keys"].append(f"avatars/{avatar_key}")

    r_av_get = client.get(avatar_url)
    assert r_av_get.status_code == 200
    assert r_av_get.content == VALID_PNG_1X1

    r_av_del = client.delete("/api/auth/avatar", headers={"Authorization": f"Bearer {token1}"})
    assert r_av_del.status_code == 200
    assert r_av_del.json()["avatar_url"] is None
    assert client.get(avatar_url).status_code == 404

    # 5. Forgot / reset password (rejects reuse, rotates session_version)
    emails.clear()
    r_fp = client.post("/api/auth/forgot-password", json={"email": test_email})
    assert r_fp.status_code == 200
    reset_otp = _extract_6digit_code(emails[0]["subject"])

    r_vo = client.post(
        "/api/auth/verify-reset-otp",
        json={"email": test_email, "otp_code": reset_otp},
    )
    assert r_vo.status_code == 200
    reset_token = r_vo.json()["reset_token"]

    r_reuse = client.post(
        "/api/auth/reset-password",
        json={"reset_token": reset_token, "new_password": "Password123"},
    )
    assert r_reuse.status_code == 400
    assert r_reuse.json()["code"] == "password_reuse"

    r_reset = client.post(
        "/api/auth/reset-password",
        json={"reset_token": reset_token, "new_password": "NewPassword456"},
    )
    assert r_reset.status_code == 200
    token2 = r_reset.json()["access_token"]

    # Old session token invalidated via session_version increment
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token1}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token2}"}).status_code == 200

    # 6. Google OAuth PKCE start + callback -> single-use oauth_code exchange
    async def fake_google_http(url, method="GET", headers=None, body=None):
        if "token" in url:
            return 200, '{"access_token":"mock-google-token"}'
        return (
            200,
            f'{{"sub":"gsub_{suffix}","email":"{test_email}","email_verified":true,"name":"Google Name","picture":"https://lh3.googleusercontent.com/mock.png"}}',
        )

    e2e_env["monkeypatch"].setattr(
        "app.api.v1.endpoints.auth._http_call", fake_google_http
    )

    r_g_start = client.get("/api/auth/google", follow_redirects=False)
    assert r_g_start.status_code == 302
    g_loc = urlsplit(r_g_start.headers["location"])
    g_params = parse_qs(g_loc.query)
    assert g_params["code_challenge_method"] == ["S256"]
    oauth_state = g_params["state"][0]

    r_g_cb = client.get(
        f"/api/auth/google/callback?code=mock_auth_code&state={oauth_state}",
        follow_redirects=False,
    )
    assert r_g_cb.status_code == 302
    fe_loc = urlsplit(r_g_cb.headers["location"])
    assert fe_loc.path == "/app.html"
    oauth_code = parse_qs(fe_loc.query)["oauth_code"][0]

    r_ex = client.post("/api/auth/google/exchange", json={"oauth_code": oauth_code})
    assert r_ex.status_code == 200
    ex_body = r_ex.json()
    assert ex_body["access_token"]
    # Custom display name preserved across Google Sign-In
    assert ex_body["user"]["full_name"] == "Sriram Verified"

    # Single-use guarantee
    assert client.post("/api/auth/google/exchange", json={"oauth_code": oauth_code}).status_code == 400


def test_forms_rules_public_upload_download_analytics_export_retention(e2e_env):
    client = e2e_env["client"]
    emails = e2e_env["emails"]
    suffix = uuid.uuid4().hex[:8]
    owner_email = f"creator_{suffix}@example.com"
    e2e_env["created_emails"].append(owner_email)

    emails.clear()
    assert client.post(
        "/api/auth/signup/request-otp",
        json={"email": owner_email, "password": "Password123", "full_name": "Form Owner"},
    ).status_code == 200
    otp = _extract_6digit_code(emails[0]["subject"])
    ver = client.post(
        "/api/auth/signup/verify-otp",
        json={"email": owner_email, "otp_code": otp},
    )
    assert ver.status_code == 200
    headers = {"Authorization": f"Bearer {ver.json()['access_token']}"}

    # Create form
    r_form = client.post(
        "/api/v1/forms",
        headers=headers,
        json={"title": "Neon Migration Intake", "description": "E2E form"},
    )
    assert r_form.status_code == 201
    form_id = r_form.json()["id"]

    # Add dropdown, conditional text, rating, and file_upload fields
    r_f1 = client.post(
        f"/api/v1/forms/{form_id}/fields",
        headers=headers,
        json={
            "label": "Experience Level",
            "field_type": "dropdown",
            "is_required": True,
            "options": [
                {"label": "Fresher", "value": "fresher"},
                {"label": "Experienced", "value": "experienced"},
            ],
        },
    )
    assert r_f1.status_code == 201
    f_exp_id = r_f1.json()["id"]

    r_f2 = client.post(
        f"/api/v1/forms/{form_id}/fields",
        headers=headers,
        json={"label": "Years", "field_type": "number", "is_required": False, "is_hidden": True},
    )
    assert r_f2.status_code == 201
    f_years_id = r_f2.json()["id"]

    r_f3 = client.post(
        f"/api/v1/forms/{form_id}/fields",
        headers=headers,
        json={"label": "Resume", "field_type": "file_upload", "is_required": True},
    )
    assert r_f3.status_code == 201
    f_file_id = r_f3.json()["id"]

    # Conditional SHOW rule
    r_rule = client.post(
        f"/api/v1/forms/{form_id}/rules",
        headers=headers,
        json={
            "name": "Show Years",
            "trigger_field_id": f_exp_id,
            "operator": "equals",
            "comparison_value": "experienced",
            "target_field_id": f_years_id,
            "action": "show",
        },
    )
    assert r_rule.status_code == 201

    # Publish & generate public link
    r_pub = client.post(f"/api/v1/forms/{form_id}/publish", headers=headers)
    assert r_pub.status_code == 200
    r_link = client.post(f"/api/v1/forms/{form_id}/generate-link", headers=headers)
    assert r_link.status_code == 200
    slug = r_link.json()["shareable_slug"]

    # Public form retrieval + start + PDF upload to Neon S3 + submit
    r_pf = client.get(f"/api/v1/public/{slug}")
    assert r_pf.status_code == 200
    r_start = client.post(f"/api/v1/public/forms/{slug}/start")
    assert r_start.status_code == 201
    session_id = r_start.json()["session_id"]

    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    r_up = client.post(
        "/api/v1/upload",
        data={"form_id": form_id},
        files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert r_up.status_code == 201
    uploaded = r_up.json()
    e2e_env["created_s3_keys"].append(f"uploads/{uploaded['stored_name']}")

    r_sub = client.post(
        f"/api/v1/public/{slug}/submit",
        json={
            "session_id": session_id,
            "responses": [
                {"field_id": f_exp_id, "value": "experienced"},
                {"field_id": f_years_id, "value": 3},
                {"field_id": f_file_id, "value": uploaded["id"]},
            ],
        },
    )
    assert r_sub.status_code == 201
    sub_body = r_sub.json()
    assert sub_body["response_id"].startswith("RESP-")

    # Signed file download from Neon S3
    r_tok = client.get(f"/api/v1/files/{uploaded['id']}", headers=headers)
    assert r_tok.status_code == 200
    dl_url = r_tok.json()["download_url"]
    r_dl = client.get(dl_url)
    assert r_dl.status_code == 200
    assert r_dl.content == pdf_bytes

    # Analytics, Paginated Responses, CSV/JSON Export, Retention & Bulk Delete
    r_ana = client.get(f"/api/v1/forms/{form_id}/analytics", headers=headers)
    assert r_ana.status_code == 200
    assert r_ana.json()["total_submissions"] == 1
    assert r_ana.json()["completion_rate"] == 100.0

    r_resps = client.get(f"/api/v1/forms/{form_id}/responses", headers=headers)
    assert r_resps.status_code == 200
    assert r_resps.json()["total"] == 1

    r_csv = client.get(f"/api/v1/forms/{form_id}/export/csv", headers=headers)
    assert r_csv.status_code == 200
    assert sub_body["response_id"] in r_csv.text

    r_json = client.get(f"/api/v1/forms/{form_id}/export/json", headers=headers)
    assert r_json.status_code == 200
    assert sub_body["response_id"] in r_json.text

    r_ret = client.patch(
        f"/api/v1/forms/{form_id}/retention",
        headers=headers,
        json={"retention_days": 30},
    )
    assert r_ret.status_code == 200

    r_del = client.post(
        f"/api/v1/forms/{form_id}/responses/bulk-delete",
        headers=headers,
        json={"response_ids": [sub_body["submission_id"]]},
    )
    assert r_del.status_code == 200
    assert r_del.json()["deleted_count"] == 1


def test_rate_limit_enforcement(e2e_env):
    client = e2e_env["client"]

    async def _run():
        db = PostgresDatabase(app.state.db_pool)
        rl_key = f"test_rl:{uuid.uuid4().hex[:8]}"
        e2e_env["created_rate_keys"].append(rl_key)
        assert (await check_rate_limit(db, rl_key, 2, 60))[0] is True
        assert (await check_rate_limit(db, rl_key, 2, 60))[0] is True
        allowed, retry_after = await check_rate_limit(db, rl_key, 2, 60)
        assert allowed is False
        assert retry_after >= 1

    client.portal.call(_run)
