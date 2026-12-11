<div align="center">
  <img src="frontend/logo.svg" alt="FormFlow Logo" width="68" height="68" />
  <h1>FormFlow</h1>
  <p><strong>Dynamic Workflow Automation &amp; Digital Data Collection System</strong></p>

  <p>
    <img src="https://img.shields.io/badge/Python-3.11%2B-0B0E14?style=for-the-badge&logo=python&logoColor=818CF8&labelColor=0B0E14&color=6366F1" alt="Python 3.11+" />
    <img src="https://img.shields.io/badge/FastAPI-API-0B0E14?style=for-the-badge&logo=fastapi&logoColor=38BDF8&labelColor=0B0E14&color=6366F1" alt="FastAPI" />
    <img src="https://img.shields.io/badge/PostgreSQL-17-0B0E14?style=for-the-badge&logo=postgresql&logoColor=818CF8&labelColor=0B0E14&color=6366F1" alt="PostgreSQL" />
    <img src="https://img.shields.io/badge/SQLAlchemy-2.0-0B0E14?style=for-the-badge&logo=sqlalchemy&logoColor=38BDF8&labelColor=0B0E14&color=6366F1" alt="SQLAlchemy 2.0" />
    <img src="https://img.shields.io/badge/JWT-Auth-0B0E14?style=for-the-badge&logo=jsonwebtokens&logoColor=818CF8&labelColor=0B0E14&color=6366F1" alt="JWT Auth" />
    <img src="https://img.shields.io/badge/Pytest-50%20Passed-0B0E14?style=for-the-badge&logo=pytest&logoColor=34D399&labelColor=0B0E14&color=6366F1" alt="Pytest 50 Passed" />
  </p>
</div>

---

## Cloudflare Deployment (`cloudflare` branch)

- **Live Deployment:** [https://formflow.gssriram.workers.dev/](https://formflow.gssriram.workers.dev/) ([App](https://formflow.gssriram.workers.dev/app) • [API Docs](https://formflow.gssriram.workers.dev/docs)). The `main` branch remains the original PostgreSQL + SQLAlchemy version; `cloudflare` adapts only the hosting integration layer with zero UI or business-logic changes.
- **Why Cloudflare Free Tier:** Always-online hosting with no payment card required, hard-capped free daily quotas (no surprise bills), and unlimited free static asset requests.

| Component | Change on `cloudflare` | Reason |
|---|---|---|
| **Database** | Cloudflare D1 (`migrations/0001_init.sql`, `app/db/d1.py`) | Replaces PostgreSQL & SQLAlchemy ORM on Workers |
| **File Storage** | Workers KV (`env.UPLOADS`) | Replaces local `uploads/` without requiring a card for R2 |
| **Static Assets** | Workers Assets (`not_found_handling = "single-page-application"`) | Serves frontend SPA routes (`/app`, `/public/*`, `/favicon.ico`) directly at the edge |
| **Password Hashing** | `PBKDF2-HMAC-SHA256` via WebCrypto in Pyodide (`app/core/security.py`) | Replaces native `bcrypt` C extension on Python Workers |
| **Debug Guard** | `DEBUG = "false"` (`wrangler.toml`) | Disables local `dev_viewer` SQL inspection routes |
| **Worker Packaging** | `pyproject.toml`, `wrangler.toml`, `app/worker.py` (removes `requirements.txt`) | Required pure-Python bundle config for `pywrangler` |

- **Safeguards Added:** `run_worker_first` isolates frontend navigation/assets from the 100,000/day Worker quota; D1 bulk queries use `json_each(?)` to stay within the 100-bound-parameter cap; bindings/secrets (`DB`, `UPLOADS`, `ASSETS`, `SECRET_KEY`, `DEBUG`) are read per request via `request.scope["env"]`; frontend `fetch`/`XHR` error parsing handles offline states and Cloudflare `1027`/`1101`/`1102`/`1105` responses cleanly; daily Worker quotas reset at `00:00 UTC` while D1/KV data persists.

---

## Core Features

- 🧩 **Schema Builder & JSONB Validation** — Build forms dynamically with `text`, `email`, `number`, `date`, `dropdown`, `multi_checkbox`, `rating`, and `file_upload` fields, drag-and-drop ordering, and PostgreSQL JSONB constraint validation.
- 🔖 **Immutable Versioning & Lifecycle States** — Manage `Draft`, `Published`, and `Archived` states; freeze live schema snapshots (`v1`, `v2`), auto-branch new drafts when editing published forms, and inspect read-only historical versions.
- ⚡ **Conditional Logic Engine** — Configure `equals`, `not_equals`, `contains`, `greater_than`, and `is_empty` rules to `show`, `hide`, or `require` target fields in real time on the client and enforce visibility rules server-side.
- 📤 **Public Submissions & File Uploads** — Share tokenized public URLs (`/app?public={slug}` or `/public/{slug}`), enforce `403`/`410` availability guards, issue `RESP-XXXXXX` tracking IDs, and stream `5 MB` file uploads via 10-minute signed download tokens.
- 🗂️ **Admin Responses Viewer** — Search, filter, inspect, export (`CSV`/`JSON`), bulk delete with audit logging, and apply data retention auto-archiving across collected submissions.
- 📊 **Real-Time Analytics** — Track start sessions, completion rates, average completion duration, and interactive Bar/Pie field distributions filtered by version and date range.

---

## Project Structure

```text
dynamic-workflow-automation/
├── app/
│   ├── main.py                      # FastAPI app, Swagger Obsidian theme, SPA & favicon routes
│   ├── api/
│   │   ├── deps.py                  # DB session & JWT Bearer dependencies
│   │   └── v1/
│   │       ├── api.py               # v1 router registration
│   │       └── endpoints/           # auth, forms, public, files, responses, health, dev_viewer
│   ├── core/                        # Pydantic settings (.env) & bcrypt/JWT utilities
│   ├── db/                          # SQLAlchemy engine, pooling, Base registry
│   ├── models/                      # ORM models (users, forms, form_versions, fields, rules, submissions, files, audit_logs)
│   ├── schemas/                     # Pydantic v2 request/response DTOs
│   └── services/                    # Form lifecycle, validator, rule engine, analytics & response management
├── alembic/                         # Database migration environment & version history
├── frontend/
│   ├── index.html                   # Single-page Obsidian-Slate studio & public form UI
│   └── logo.svg                     # Brand SVG mark
├── scripts/
│   └── verify_db.py                 # PostgreSQL socket & SQLAlchemy connectivity probe
├── tests/
│   ├── pytest.ini                   # Pytest configuration & third-party warning filters
│   ├── conftest.py                  # Isolated workflow_automation_test_db fixtures & upload cleanup
│   └── test_*.py                    # 50 integration and unit tests
├── uploads/                         # Local file upload storage (.gitkeep tracked)
├── alembic.ini                      # Alembic CLI config
├── requirements.txt                 # Python dependencies
├── .env.example                     # Environment template
└── .gitignore                       # Git exclusions (.env, caches, venv, uploads/*)
```

---

## Setup & Usage

**Prerequisites:** Python `3.11+` and PostgreSQL `15+` running locally.

1. **Create a virtual environment and install dependencies**
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure environment variables**
   ```powershell
   Copy-Item .env.example .env
   ```
   Update PostgreSQL credentials (`POSTGRES_SERVER`, `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`) and `SECRET_KEY` inside `.env`.

3. **Run database migrations**
   ```powershell
   python scripts/verify_db.py
   python -m alembic upgrade head
   ```

4. **Start the development server**
   ```powershell
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
   - **Web Application:** `http://127.0.0.1:8000/app`
   - **API Docs (Swagger):** `http://127.0.0.1:8000/docs`
   - **ReDoc Specification:** `http://127.0.0.1:8000/redoc`

5. **Run the automated test suite**
   ```powershell
   python -m pytest tests -v
   ```
   Tests automatically isolate into `workflow_automation_test_db` and clean up temporary upload files after execution without affecting live database records.

---

## API Overview

| Domain | Method | Endpoint | Description | Auth |
|---|---|---|---|:---:|
| **Auth** | `POST` | `/api/v1/auth/signup` | Register administrator account | — |
| | `POST` | `/api/v1/auth/signin` | Authenticate and receive JWT Bearer token | — |
| | `GET` | `/api/v1/auth/me` | Fetch current authenticated profile | Yes |
| **Forms** | `GET` / `POST` | `/api/v1/forms` | List user forms or create a new draft | Yes |
| | `GET` / `PUT` / `DELETE` | `/api/v1/forms/{id}` | Inspect, update draft metadata, or delete form | Yes |
| | `POST` / `PUT` / `DELETE` | `/api/v1/forms/{id}/fields`, `/api/v1/fields/{id}` | Manage questions, options, and JSONB constraints | Yes |
| | `PATCH` | `/api/v1/forms/{id}/reorder-fields` | Persist question order index | Yes |
| | `POST` / `GET` | `/api/v1/forms/{id}/rules`, `/api/v1/rules/{id}` | Manage conditional visibility & requirement rules | Yes |
| **Versioning** | `POST` | `/api/v1/forms/{id}/publish` | Freeze draft into an immutable active snapshot | Yes |
| | `POST` | `/api/v1/forms/{id}/new-draft` | Branch a new draft version from published schema | Yes |
| | `GET` | `/api/v1/forms/{id}/versions` | List version snapshots & inspect historical schemas | Yes |
| **Public & Files** | `POST` | `/api/v1/forms/{id}/generate-link` | Generate public shareable form slug | Yes |
| | `GET` | `/api/v1/public/forms/{slug}` | Fetch sanitized public schema (`403`/`410` guarded) | — |
| | `POST` | `/api/v1/public/forms/{slug}/start` | Start respondent session tracking | — |
| | `POST` | `/api/v1/public/forms/{slug}/submit` | Validate & submit responses (`RESP-XXXXXX`) | — |
| | `POST` / `GET` | `/api/v1/upload`, `/api/v1/files/{file_id}`, `/api/v1/download` | Upload `<=5 MB` file & stream via signed token | Mixed |
| **Responses** | `GET` | `/api/v1/forms/{id}/responses` | Filter, search, and paginate responses | Yes |
| | `GET` | `/api/v1/forms/{id}/export/csv`, `/export/json` | Download responses in CSV or JSON | Yes |
| | `POST` / `PATCH` | `/api/v1/forms/{id}/responses/bulk-delete`, `/retention` | Bulk delete responses & configure retention archiving | Yes |
| **Analytics** | `GET` | `/api/v1/forms/{id}/analytics` | Metrics, completion rate, duration & chart breakdowns | Yes |
| **Health** | `GET` | `/api/v1/health`, `/api/v1/health/db` | Application liveness & PostgreSQL connectivity probe | — |

---

<div align="center">
  <sub>Built with FastAPI, PostgreSQL, SQLAlchemy 2.0, and Chart.js • FormFlow</sub>
</div>
