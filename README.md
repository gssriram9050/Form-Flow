<div align="center">
  <img src="frontend/logo.png" alt="FormFlow Logo" width="84" height="84" />
  <h1>FormFlow</h1>
  <p><strong>Dynamic Workflow Automation &amp; Digital Data Collection Platform</strong></p>

  <p>
    <img src="https://img.shields.io/badge/Cloudflare-Workers-090D16?style=for-the-badge&logo=cloudflare&logoColor=F38020&labelColor=090D16&color=6366F1" alt="Cloudflare Workers" />
    <img src="https://img.shields.io/badge/Python-3.13%2B-090D16?style=for-the-badge&logo=python&logoColor=818CF8&labelColor=090D16&color=6366F1" alt="Python 3.13+" />
    <img src="https://img.shields.io/badge/FastAPI-ASGI-090D16?style=for-the-badge&logo=fastapi&logoColor=38BDF8&labelColor=090D16&color=6366F1" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Cloudflare-D1-090D16?style=for-the-badge&logo=sqlite&logoColor=38BDF8&labelColor=090D16&color=6366F1" alt="Cloudflare D1" />
    <img src="https://img.shields.io/badge/Workers-KV-090D16?style=for-the-badge&logo=cloudflareworkers&logoColor=34D399&labelColor=090D16&color=6366F1" alt="Workers KV" />
    <img src="https://img.shields.io/badge/Auth-Google%20OAuth%20%2B%20OTP-090D16?style=for-the-badge&logo=google&logoColor=818CF8&labelColor=090D16&color=6366F1" alt="Google OAuth and Email OTP" />
  </p>

  <p>
    <a href="https://formflow.gssriram.workers.dev/">Live Homepage</a> &bull;
    <a href="https://formflow.gssriram.workers.dev/app?mode=signup">Sign Up</a> &bull;
    <a href="https://formflow.gssriram.workers.dev/app?mode=signin">Login</a> &bull;
    <a href="https://formflow.gssriram.workers.dev/privacy">Privacy Policy</a> &bull;
    <a href="https://formflow.gssriram.workers.dev/terms">Terms of Service</a>
  </p>
</div>

---

## Overview

**FormFlow** is a serverless workflow and digital data collection platform built on **Cloudflare Workers**, **FastAPI**, **Cloudflare D1**, and **Workers KV**. Creators design validated schemas, automate dynamic branching rules, publish immutable form versions via public links, and analyze responses in real time.

> This `cloudflare` branch adapts FormFlow to run natively on Cloudflare's edge platform. The original local PostgreSQL + SQLAlchemy + Alembic version lives on `main`.

---

## How FormFlow Works

1. **Build Custom Forms** — Combine `text`, `email`, `number`, `date`, `dropdown`, `radio`, `multi_checkbox`, `rating`, and `file_upload` fields with drag-and-drop ordering and JSON validation constraints.
2. **Automate with Conditional Logic & Versioning** — Evaluate `equals`, `not_equals`, `contains`, `greater_than`, and `is_empty` rules to dynamically `show`, `hide`, or `require` target fields across browser and server. Manage `Draft`, `Published`, and `Archived` states with immutable version snapshots (`v1`, `v2`, ...).
3. **Collect Public Responses** — Share `/public/{slug}` (or `/app?public={slug}`) with availability controls, draft autosave, `RESP-XXXXXX` tracking receipts, and validated `<= 5 MB` attachments (`pdf`, `doc`, `docx`, `jpg`, `png`).
4. **Monitor & Export Analytics** — Search and filter submissions, apply retention policies, export CSV/JSON records with audit logging, and inspect completion metrics and Bar/Pie field distributions.

---

## Cloudflare Edge Architecture

| Layer | Technology | Responsibility |
|---|---|---|
| **Edge Entry & API** | Cloudflare Python Workers (`app/worker.py`, `workers-py`, FastAPI ASGI) | Routes `/`, `/app`, `/public/*`, API v1 endpoints, Google OAuth callbacks, validation, and background tasks |
| **Database** | Cloudflare D1 (`formflow-db`, `migrations/0001_init.sql`, `0002_auth_otp_google_security.sql`) | Edge SQLite persistence for users, OTP codes, rate limits, forms, versions, fields, rules, submissions, and audit logs |
| **File & Avatar Storage** | Cloudflare Workers KV (`env.UPLOADS`) | Stores respondent attachments and uploaded profile avatars served via signed tokens |
| **Static Assets & 404** | Cloudflare Workers Assets (`frontend/`, `not_found_handling = "404-page"`, `_headers`) | Serves `/home.html`, `/index.html`, `/privacy.html`, `/terms.html`, `/logo.png`, and branded auto-redirect `/404.html` (blocking `/docs`, `/redoc`, `/openapi.json`, `/dev/*`) |
| **Authentication** | Google OAuth 2.0 (PKCE `S256`) + Email OTP | Passwordless Google Sign-In or PBKDF2-HMAC-SHA256 signup verified via 6-digit SHA-256 OTP (`HttpOnly; Secure; SameSite=Lax` sessions + `session_version`) |
| **Transactional Email** | Resend REST API (`no-reply@gssriram.live`) | Sends Signup OTP, Welcome Onboarding, Password Reset OTP, Sign-In Alert, and Password Changed Security Alert emails |

---

## Project Structure

```text
dynamic-workflow-automation/
├── app/
│   ├── worker.py                    # Cloudflare Python Worker entrypoint
│   ├── main.py                      # FastAPI app, security headers/CORS middleware, 404 handler, API mounts
│   ├── api/
│   │   ├── deps.py                  # D1 binding, Cookie/Bearer JWT + session_version dependencies
│   │   └── v1/endpoints/            # auth, forms, responses, public, files, health
│   ├── core/                        # config, runtime_env, errors, rate_limit, security
│   ├── db/d1.py                     # Async Cloudflare D1 adapter & row mappers
│   ├── schemas/                     # Pydantic v2 request/response schemas
│   └── services/                    # auth_service, email_service, form_service, conditional_engine, field_validator, analytics_service, response_management_service
├── frontend/
│   ├── home.html                    # Public landing page (/)
│   ├── index.html                   # Studio workspace, Auth UI (/app?mode=signup|signin), and Public Respondent form
│   ├── privacy.html                 # Privacy Policy (/privacy)
│   ├── terms.html                   # Terms of Service (/terms)
│   ├── 404.html                     # Branded 404 page with 3s progress bar redirect to /
│   ├── logo.png / logo.svg          # Official FormFlow brand icons
│   └── _headers                     # Cloudflare edge CSP & security headers
├── migrations/                      # D1 SQLite migrations
├── pyproject.toml                   # Pure-Python Worker dependencies & pywrangler configuration
└── wrangler.toml                    # Worker name, D1/KV bindings, Assets 404 handling & run_worker_first routes
```

---

## Local Development & Deployment

Store local secrets in `.dev.vars` (gitignored — never commit secrets to Git or `wrangler.toml`):

- `SECRET_KEY`, `SESSION_SECRET`
- `RESEND_API_KEY`, `RESEND_FROM_EMAIL`
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`
- `APP_NAME`, `APP_BASE_URL`, `APP_FRONTEND_URL`, `SUPPORT_EMAIL`, `OWNER_DETAILS`

```powershell
# Authenticate Wrangler with your Cloudflare account
npx wrangler login

# Apply D1 migrations locally and run local edge emulator
npx wrangler d1 migrations apply formflow-db --local
npx wrangler dev

# Apply D1 migrations & upload encrypted secrets to production
npx wrangler d1 migrations apply formflow-db --remote
npx wrangler secret bulk .dev.vars

# Deploy Worker & static assets to Cloudflare
npx wrangler deploy
```

---

## Legal & Contact

- **Homepage:** [https://formflow.gssriram.workers.dev/](https://formflow.gssriram.workers.dev/)
- **Privacy Policy:** [https://formflow.gssriram.workers.dev/privacy](https://formflow.gssriram.workers.dev/privacy)
- **Terms of Service:** [https://formflow.gssriram.workers.dev/terms](https://formflow.gssriram.workers.dev/terms)
- **Support & Contact:** [gssriram@gssriram.live](mailto:gssriram@gssriram.live)

---

<div align="center">
  <sub>&copy; 2026 Sriram G S. All rights reserved.</sub>
</div>
