<div align="center">
  <img src="frontend/logo.svg" alt="FormFlow Logo" width="68" height="68" />
  <h1>FormFlow</h1>
  <p><strong>Dynamic Workflow Automation &amp; Digital Data Collection System</strong></p>

  <p>
    <img src="https://img.shields.io/badge/Cloudflare-Workers-0B0E14?style=for-the-badge&logo=cloudflare&logoColor=F38020&labelColor=0B0E14&color=6366F1" alt="Cloudflare Workers" />
    <img src="https://img.shields.io/badge/Python-3.13%2B-0B0E14?style=for-the-badge&logo=python&logoColor=818CF8&labelColor=0B0E14&color=6366F1" alt="Python 3.13+" />
    <img src="https://img.shields.io/badge/FastAPI-ASGI-0B0E14?style=for-the-badge&logo=fastapi&logoColor=38BDF8&labelColor=0B0E14&color=6366F1" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Cloudflare-D1-0B0E14?style=for-the-badge&logo=sqlite&logoColor=38BDF8&labelColor=0B0E14&color=6366F1" alt="Cloudflare D1" />
    <img src="https://img.shields.io/badge/Workers-KV-0B0E14?style=for-the-badge&logo=cloudflareworkers&logoColor=34D399&labelColor=0B0E14&color=6366F1" alt="Workers KV" />
    <img src="https://img.shields.io/badge/Auth-OTP%20%2B%20Google%20PKCE-0B0E14?style=for-the-badge&logo=google&logoColor=818CF8&labelColor=0B0E14&color=6366F1" alt="OTP + Google OAuth PKCE" />
  </p>
</div>

---

## Live Production (`cloudflare` branch)

- **Web Application:** [https://formflow.gssriram.workers.dev/app](https://formflow.gssriram.workers.dev/app)
- **Interactive API Docs (Swagger UI):** [https://formflow.gssriram.workers.dev/docs](https://formflow.gssriram.workers.dev/docs)
- **Service Status Root:** [https://formflow.gssriram.workers.dev/](https://formflow.gssriram.workers.dev/)
- *(Note: `main` hosts the original local PostgreSQL + SQLAlchemy + Alembic version; this `cloudflare` branch adapts the application to run natively on Cloudflare Workers.)*

---

## Production Architecture

| Layer | Technology on `cloudflare` | Role |
|---|---|---|
| **Compute** | Cloudflare Python Workers (`app/worker.py`, `workers-py`, FastAPI ASGI) | Executes REST API routes, OAuth callbacks, validation, and email scheduling at the edge |
| **Database** | Cloudflare D1 (`formflow-db`, `migrations/0001_init.sql` & `0002_auth_otp_google_security.sql`, `app/db/d1.py`) | Serverless SQLite persistence for users, OTPs, rate limits, forms, versions, fields, rules, submissions, and audit logs |
| **File Storage** | Cloudflare Workers KV (`env.UPLOADS`) | Stores validated `<= 5 MB` respondent uploads (`pdf`, `doc`, `docx`, `jpg`, `png`) |
| **Static Assets** | Cloudflare Workers Assets (`frontend/`, `not_found_handling = "single-page-application"`, `_headers`) | Serves the Obsidian-Slate SPA at the edge while `run_worker_first` routes `/api*`, `/docs`, `/public`, `/upload`, `/files/*`, `/download`, `/health*` to Python |
| **Email Delivery** | Resend REST API via `workers.fetch` + `wait_until` (`app/services/email_service.py`) | Delivers theme-matched HTML + plain-text Signup OTP, Welcome, Reset OTP, and Password Changed Security Alert emails |
| **Google Sign-In** | OAuth 2.0 Authorization Code + PKCE (`S256`) | Minimal `openid email profile` scope verifying `email_verified`, linking accounts safely, and hydrating `avatar_url` |

---

## Security Controls

- **Verified Onboarding & Password Resets:** Account creation requires a 6-digit SHA-256-hashed OTP (`10m` expiry, max `5` attempts, `60s` resend cooldown, `3/15m` per email & `10/15m` per IP in `rate_limits`). Forgot-password responses are non-enumerating and issue single-use `reset_token`s.
- **Session & Password Hardening:** Passwords use salted `PBKDF2-HMAC-SHA256` (`100,000` iterations via WebCrypto/hashlib) requiring `>= 8` characters with uppercase, lowercase, and numeric characters. Sessions issue `HttpOnly; Secure; SameSite=Lax` signed cookies (`ff_session`) alongside Bearer JWTs bound to `type == "access_token"` and `session_version` (password resets increment `session_version`, immediately invalidating prior tokens).
- **Google OAuth PKCE (`S256`):** Stores signed PKCE `code_verifier` and anti-CSRF `state` in an `HttpOnly; Secure; SameSite=Lax` cookie (`ff_oauth`) and validates `constant_time_compare` on callback.
- **Strict Ownership / IDOR Protection:** All form, field, nested field, conditional rule, version, submission, analytics, CSV/JSON export, retention, and file-download-token endpoints enforce `CurrentUser` and strict `owner_id` authorization checks; public submissions validate uploaded file claims (`submission_id IS NULL`), enforce `403`/`410` on draft/archived slugs, cap JSON payloads at `256 KB`, and rate-limit submissions per IP.
- **CORS, XSS & Security Headers:** Dynamic `SecurityAndCORSMiddleware` (paired with `frontend/_headers` for static assets) enforces a strict `Origin` allowlist derived from `APP_BASE_URL` (no `*` with credentials), `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, and `Permissions-Policy`. All user-controlled strings and file attributes are escaped in `frontend/index.html`.

---

## Core Features

- 🧩 **Schema Builder & Constraint Validation** — Build forms dynamically with `text`, `email`, `number`, `date`, `dropdown`, `radio`, `multi_checkbox`, `rating`, and `file_upload` fields, drag-and-drop ordering, and JSON validation rules.
- 🔖 **Immutable Versioning & Lifecycle States** — Manage `Draft`, `Published`, and `Archived` states; freeze live schema snapshots (`v1`, `v2`), branch new drafts from published forms, and inspect read-only historical versions.
- ⚡ **Conditional Logic Engine** — Configure `equals`, `not_equals`, `contains`, `greater_than`, and `is_empty` rules to `show`, `hide`, or `require` target fields live in the browser and enforce them server-side.
- 📤 **Public Submissions & File Uploads** — Share `/public/{slug}` or `/app?public={slug}`, enforce draft/archive guards, return `RESP-XXXXXX` tracking receipts, and stream uploaded attachments via 10-minute signed download tokens.
- 🗂️ **Responses & Retention Management** — Search, filter, inspect, export (`CSV`/`JSON`), bulk delete with audit logging, and apply retention auto-archiving.
- 📊 **Analytics Dashboard** — Track started sessions, completion rates, average completion duration, and interactive Bar/Pie field distributions filtered by version and date range.

---

## Repository Structure

```text
dynamic-workflow-automation/
├── app/
│   ├── worker.py                    # Cloudflare Python Worker ASGI entrypoint
│   ├── main.py                      # FastAPI app, SecurityAndCORSMiddleware, WorkerEnvMiddleware, /docs theme, /public & /app routes
│   ├── api/
│   │   ├── deps.py                  # D1 binding, Cookie/Bearer JWT + session_version auth dependencies
│   │   └── v1/endpoints/            # auth (OTP, reset, Google OAuth), forms, responses, public, files, health
│   ├── core/                        # config, runtime_env, errors, rate_limit, security (PBKDF2, PKCE, JWT, cookies)
│   ├── db/d1.py                     # Async Cloudflare D1 SQLite adapter & row mappers
│   ├── schemas/                     # Pydantic v2 DTOs
│   └── services/                    # auth_service, email_service, form_service, conditional_engine, field_validator, analytics_service, response_management_service
├── frontend/
│   ├── index.html                   # Single-page Obsidian-Slate studio & public form UI
│   ├── logo.svg                     # Brand SVG icon
│   └── _headers                     # Cloudflare Assets security headers
├── migrations/
│   ├── 0001_init.sql                # Base schema (users, forms, versions, fields, rules, submissions, files, audit_logs)
│   └── 0002_auth_otp_google_security.sql  # Nullable password, google_sub, avatar_url, email_verified, session_version, otp_verifications, rate_limits
├── pyproject.toml                   # Pure-Python Worker dependencies & uv/pywrangler config
└── wrangler.toml                    # Worker name, D1 & KV bindings, Assets SPA routing & run_worker_first
```

---

## Environment Variables & Secrets (Names Only)

Store local development values in `.dev.vars` (gitignored) and sync to Cloudflare Workers via `npx wrangler secret bulk .dev.vars` (or `npx wrangler secret put <KEY>`). Never commit secret values or add them to `wrangler.toml`.

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Primary HMAC-SHA256 signing key for JWT access, reset, OAuth state, and download tokens |
| `SESSION_SECRET` | Session signing secret configured in `.dev.vars` and production Worker secrets |
| `RESEND_API_KEY` | Resend API key used by `app/services/email_service.py` |
| `RESEND_FROM_EMAIL` | Sender address for transactional emails |
| `GOOGLE_CLIENT_ID` | Google OAuth 2.0 Web Client ID |
| `GOOGLE_CLIENT_SECRET` | Google OAuth 2.0 Web Client Secret |
| `APP_NAME` | Brand name rendered in email headers/subjects (e.g., `FormFlow`) |
| `APP_BASE_URL` | Canonical origin used for OAuth `redirect_uri`, CORS allowlist, and email links |
| `APP_FRONTEND_URL` | Frontend application URL configured in Worker environment |
| `SUPPORT_EMAIL` | Support contact address displayed in email footers |
| `OWNER_DETAILS` | Organization/owner attribution line in email footers |

---

## Local Verification & Production Deployment

```powershell
# 1. Apply migrations to local D1
npx wrangler d1 migrations apply formflow-db --local

# 2. Apply schema update to remote D1 (when deploying updates)
npx wrangler d1 migrations apply formflow-db --remote
# (Or execute a specific migration file with: npx wrangler d1 execute formflow-db --remote --file=./migrations/0002_auth_otp_google_security.sql)

# 3. Upload encrypted secrets to Cloudflare Workers
npx wrangler secret bulk .dev.vars
npx wrangler secret list

# 4. Deploy Worker & static assets
npx wrangler deploy
```

---

<div align="center">
  <sub>Built with FastAPI, Cloudflare Workers, D1, Workers KV, Resend &amp; Chart.js • FormFlow</sub>
</div>
