# JD Portal (HR Recruitment Portal / ATS) — Project Technical Audit

| | |
|---|---|
| **Audit date** | 2026-12-01 |
| **Repository** | `/Users/anmolsmac/Downloads/JD_Portal-main` |
| **Branch / HEAD** | `feat/api-portal-email-init-admin` @ `f121187` (2026-11-26), 87 commits. The working tree also has 8 modified and 8 untracked paths. The audit reflects the **working tree**. |
| **Method** | Static reading of source, plus read-only checks (ruff, mypy, tsc, eslint, prettier, a pure-unit pytest subset, `npm audit`, SQLAlchemy metadata introspection, `alembic heads`, AST enumeration of routes). |
| **Scope rule** | Investigation only. No application code, dependency, Docker, DB, hosting or environment configuration was changed. No secret value is reproduced in this report. |

### How to read this report

Every claim is tagged by confidence where it matters:

- **Verified** means read in source or produced by a command run during this audit.
- **Inferred** means a reasoned conclusion from verified facts, not observed at runtime.
- **Unable to verify** means it could not be checked in this environment. See the list in §24.3.

Requirement IDs (e.g. `CV-05`, `AUTH-06`) refer to `docs/requirements.md`.

### Contents

1. Executive Summary · 2. Project Overview · 3. Technology Stack · 4. Repository Structure · 5. File-by-File Inventory · 6. Frontend · 7. Backend · 8. API · 9. Database · 10. AI and Matching · 11. File Storage · 12. Background Jobs and Caching · 13. Docker and Infrastructure · 14. Environment Configuration · 15. Security Audit · 16. Performance · 17. Testing and Quality · 18. Dependencies · 19. Deployment · 20. Data Flow · 21. Feature Matrix · 22. Known Issues · 23. Roadmap · 24. Final Assessment · 25. Glossary

---

## 1. Executive Summary

**What it is.** An internal, HR-only Applicant Tracking System. It is a monorepo with a Next.js 14 front end (`apps/web`) and a FastAPI back end (`apps/api`). Data lives in PostgreSQL, files in S3-compatible storage (MinIO), and background work runs on Celery with Redis/Valkey. CV parsing, ATS checks and candidate–job matching are **deterministic, rule-based and fully local**. No LLM, no external AI API and no embeddings are used.

**Overall state.** The core recruiting workflow is implemented end to end, from the UI through the API to the database. That covers:
- jobs
- candidates
- CV upload and parsing
- match scoring
- the pipeline board
- notes
- email
- ratings
- analytics
- exports
- user and org settings
- GDPR-style export, anonymize and delete

Four optional modules are **off by default**:
- public careers
- interviews
- offers
- requisitions

**Only public careers has a front end.** Interviews, offers and requisitions are backend-only. The audit-log viewer is also backend-only.

**Strengths (verified).**
- Clean router → service → model layering.
- Consistent error envelope.
- Argon2 password hashing and short-lived JWTs.
- Refresh-token rotation with Redis revocation.
- Login lockout and rate limits.
- Record-level job scoping with 404-not-403 semantics.
- The CV engine is a pure Python package with no FastAPI imports.
- Advisory-only scoring with an explanation payload.
- No protected attributes are used as scoring features.
- A production settings validator rejects weak secrets.
- The production compose file publishes only Caddy ports.

**Headline concerns (verified unless noted).**

| # | Concern | Severity |
|---|---|---|
| 1 | `next@14.2.35` is flagged by `npm audit` (critical, advisory range `<=16.3.0-preview.10`). Reachability in this app is only partly verified. | High |
| 2 | `.recovery/env-from-container.env` holds a production environment dump. It is **untracked but not git-ignored**, so `git add -A` would commit it. Key names were inspected; values were not read. | Medium |
| 3 | Global search returns any org candidate to any logged-in role. It has no record-level filter, which contradicts AUTH-06. | Medium |
| 4 | Anonymize and retention do not scrub CV files, parsed CV text, notes or email bodies. Retention can abort on a storage `ClientError`. | Medium |
| 5 | Unauthenticated public apply overwrites existing candidate profile fields by email (only when public careers is enabled). | Medium |
| 6 | Offer endpoints (optional module) have no org, record or status checks. A DRAFT offer can be "accepted". | Medium (module off by default) |
| 7 | The CPU-bound CV parse and the blocking ClamAV socket run inside async request handlers. The production API runs a single uvicorn worker. | Medium (performance and availability) |
| 8 | `RuleBasedParser.parse` calls `spacy.load()` on every parse. No cache exists in `parser.py`. | Medium (performance) |
| 9 | CI does not currently pass locally: 15 ruff errors, 6 files fail `ruff format`, 7 mypy errors, and 25 source files fail `prettier --check`. | Medium |
| 10 | No Python lock file. Production builds resolve dependency ranges at build time. | Medium |
| 11 | Roughly 600 build artifacts from an abandoned Cloudflare/vinext build are tracked in git (18 MB). | Low |

**No Critical vulnerability in first-party code was confirmed.** The only item labelled "critical" is the `npm audit` rating for the Next.js advisories.

**Production readiness (inferred).** It is suitable for a single-tenant internal deployment on one Docker host, with the caveats in §15, §16 and §22. It is not horizontally scalable as written. Runtime state could **not** be verified, because the Docker socket was not accessible from the audit sandbox.

---

## 2. Project Overview

| Item | Value (verified) |
|---|---|
| Product | Internal HR recruitment portal. There is no public sign-up and no candidate login. |
| Tenancy | Single organization in practice. Tables carry `org_id`, but several queries filter by it inconsistently (see §15). |
| Roles | `super_admin`, `hr_admin`, `recruiter`, `hiring_manager`, `interviewer`. |
| Editor roles | `super_admin`, `hr_admin`, `recruiter`. They may mutate candidates, jobs and applications. |
| Admin roles | `super_admin`, `hr_admin`. They manage users, org settings, exports and compliance. |
| Role source | Read from the DB on every request, not from the JWT. |
| Default org name | Hard-coded fallback `CA PLUS Tech Pvt. Ltd.` in `app/core/config.py` and `apps/web/lib/server-api.ts`. |
| Locale and currency | Currency and unit fields exist on the CTC columns (e.g. `current_ctc_amount`, `_currency`, `_unit`). INR-oriented docs. |
| Governing project rules | `.cursor/rules/project.mdc`: router → service → model, audit log on mutations, advisory-only scores, no PII in logs. |
| Actual deployment target | A macOS host running Docker Desktop, exposed through a **Cloudflare Quick Tunnel** (`CADDYFILE=Caddyfile.tunnel`, `APP_ENV=production` in the local `.env`). Source: `scripts/macos/*`, `Makefile` and non-secret keys in `.env`. |

**Feature flags** (`ENABLE_PUBLIC_CAREERS`, `ENABLE_INTERVIEWS`, `ENABLE_OFFERS`, `ENABLE_REQUISITIONS`, `ENABLE_AUDIT_UI`) are all `false` in `.env.example`, `.env.production.example` and the local `.env`. When a flag is off, `DisabledFeatureMiddleware` answers 404 for the module's routes and the UI hides it.

---

## 3. Complete Technology Stack

### 3.1 Backend (`apps/api`)

| Area | Technology | Evidence |
|---|---|---|
| Language | Python 3.11 in Docker and CI. The local `.venv` is 3.12.16. `requires-python >=3.11,<3.13`. | `Dockerfile`, `ci.yml`, `pyproject.toml` |
| Web framework | FastAPI (declared `>=0.115,<1.0`, local 0.165.0), uvicorn[standard] | `main.py` |
| ORM and DB driver | SQLAlchemy 2.0.58 async + asyncpg for the API. psycopg 3 (sync) for Celery workers. | `core/db.py` |
| Migrations | Alembic 1.20 (async env), 12 revisions, single head `20261125_0012` | `alembic/versions` |
| Validation and settings | Pydantic v2, pydantic-settings | `core/config.py`, `schemas/*` |
| Auth | PyJWT (HS256), argon2-cffi | `core/security.py` |
| Tasks | Celery 5.7 with Redis/Valkey broker (db1) and result backend (db2) | `workers/celery_app.py` |
| Object storage | boto3 1.35.x (pinned `<1.36`) against MinIO or any S3 endpoint | `core/storage.py` |
| CV extraction | pdfplumber (primary), pypdf (fallback), pypdfium2 + pytesseract (OCR when text < 200 chars), python-docx | `cv_engine/extract.py` |
| NLP | spaCy 3.8 `en_core_web_sm` (NER fallback for name, org, location), scikit-learn TF-IDF (title similarity only) | `cv_engine/parser.py`, `matcher.py` |
| Documents out | reportlab (PDF summaries and offer PDF), openpyxl (Excel export) | `services/pdf_summary.py`, `excel_export.py` |
| Email | stdlib `smtplib` through a Celery task | `workers/tasks.py` |
| Antivirus | Optional ClamAV clamd over TCP (INSTREAM) | `services/clamav.py` |
| Quality tools | ruff, mypy (strict), pytest + pytest-asyncio + pytest-cov, httpx | `pyproject.toml` |

### 3.2 Frontend (`apps/web`)

| Area | Technology | Evidence |
|---|---|---|
| Framework | Next.js **14.2.35**, App Router, `output: "standalone"` | `package.json`, `next.config.mjs` |
| UI library | React 18.3.1 per lockfile (the local `node_modules` has drifted to React 19, see §22) | `package-lock.json` |
| Language | TypeScript, `strict` and `noUncheckedIndexedAccess` | `tsconfig.json` |
| Styling | Tailwind 3.4, shadcn/ui-style components on Radix primitives, `class-variance-authority`, `tailwind-merge`, `next-themes` | `components/ui/*` |
| Data fetching | TanStack Query 5, a hand-written fetch client (`lib/api.ts`) | `app/providers.tsx` |
| Forms | React Hook Form 7 + Zod 4.6.7 + `@hookform/resolvers` 7 | login page, form components |
| Drag and drop | `@dnd-kit/core` (kanban). `@dnd-kit/sortable` is declared but has 0 imports. | `pipeline-board.tsx` |
| Charts | recharts 3.11 | dashboard |
| Toasts and icons | sonner, lucide-react | |
| E2E | Playwright 1.49 (9 specs, plus separate screenshot specs) | `apps/web/e2e` |

### 3.3 Data and infrastructure

| Area | Technology |
|---|---|
| Database | PostgreSQL 16 (`pgvector/pgvector:pg16` image). Extensions `vector` and `pg_trgm` are created by migration 0001. **`vector` is not used by any column.** |
| Cache, broker, rate limits | Valkey 8 (Redis-compatible), `valkey/valkey:8-alpine` |
| Object storage | MinIO (`cgr.dev/chainguard/minio:latest`, `minio-client:latest`) |
| Reverse proxy | Caddy 2 (`caddy:2-alpine`) |
| Dev mail | Mailpit (`axllent/mailpit:latest`) |
| Antivirus (optional) | `clamav/clamav:1.4` |
| Containers | Docker Compose (dev, prod, e2e), `python:3.11-slim`, `node:20-alpine`, `mcr.microsoft.com/playwright:v1.49.1-jammy` |
| Tunnel | Cloudflare Quick Tunnel (LaunchAgent script) |
| CI | GitHub Actions (`.github/workflows/ci.yml`) |
| Hooks | pre-commit (ruff, mypy, eslint, prettier, detect-private-key) |

### 3.4 Technologies present but **not** used (verified)

- pgvector columns or embeddings
- an LLM or an external AI API
- Next.js server actions and `next/image`
- Next middleware
- MFA (the `users.mfa_secret` column exists but is never read or written)
- server-side caching of data
- a Python lock file

---

## 4. Repository Structure

```
JD_Portal-main/
├── .cursor/rules/            3 rule files (project, backend, frontend)
├── .github/workflows/ci.yml  CI (lint, type check, tests, migrations, web build)
├── .recovery/                UNTRACKED, NOT IGNORED: docker audit scripts + env dump (see S-03)
├── apps/
│   ├── api/                  FastAPI service
│   │   ├── alembic/versions/   12 migrations
│   │   ├── app/
│   │   │   ├── cli/            init_admin, reference_data, remove_user, retention, cleanup_demo
│   │   │   ├── core/           config, db, redis, security, middleware, deps, storage, errors, features, logging
│   │   │   ├── cv_engine/      pure-Python parser, ATS check, matcher, explain, skills taxonomy, quick_fill/
│   │   │   ├── models/         SQLAlchemy models (32 tables)
│   │   │   ├── routers/        19 routers, 110 endpoints
│   │   │   ├── schemas/        Pydantic request and response models
│   │   │   ├── services/       business logic
│   │   │   └── workers/        celery_app.py, tasks.py
│   │   ├── scripts/            helper scripts
│   │   └── tests/              pytest suite (285 test functions) + golden CV fixtures
│   └── web/                  Next.js app
│       ├── app/                (auth) (portal) (public) route groups
│       ├── components/         ui/, candidates/, jobs/, careers/, layout/, settings/
│       ├── hooks/  lib/  types/  e2e/
│       └── .cloudflare/        18 MB, 602 tracked files, abandoned build output (see §22)
├── docs/                     spec, split docs, hosting audits, screenshots (141 images)
├── scripts/                  backup.sh, restore.sh, generate-secrets.sh, macos/ (tunnel + stack)
├── Caddyfile  Caddyfile.tunnel
├── docker-compose.yml  docker-compose.prod.yml  docker-compose.e2e.yml
├── Makefile  .env.example  .env.production.example  README.md
```

**Counts** (verified, `git ls-files` and a directory walk):

| Metric | Value |
|---|---|
| Tracked files | **1,235** |
| …of which committed Cloudflare build output (`apps/web/.cloudflare`) | 602 |
| …of which screenshots under `docs/*screenshots` | 141 |
| Hand-authored tracked files, excluding the two groups above | **492** |
| Tracked directories (distinct dirnames) | 118 (83 excluding build output) |
| Untracked paths in the working tree | `.recovery/`, 4 hosting/deployment audit docs, `schemas/email.py`, `tests/test_portal_email.py` |
| Python modules under `apps/api/app` | see §5 |

---

## 5. File-by-File Inventory

The tables below cover every tracked **hand-authored** file. The 602 files in `apps/web/.cloudflare/` (generated bundles) and the 141 documentation screenshots are summarized in the notes and not listed.

**How purpose is derived.** The Purpose column is the first line of the file's module docstring or leading comment, extracted programmatically. `–` means the file has no header comment. It does *not* mean the file is unused. Directory-level roles are described first.

**Directory roles (verified by reading):**

| Directory | Role | Notes |
|---|---|---|
| `apps/api/app/core` | Cross-cutting infrastructure | `config.py` holds production hardening. `deps.py` holds RBAC and job scoping. |
| `apps/api/app/routers` | HTTP layer only | 19 files. Business logic is in services, as the project rules require. |
| `apps/api/app/services` | Business logic | Largest: `applications.py` (apply, stage moves, board), `analysis.py`, `cv_processing.py`, `candidate_delete.py`, `compliance.py`. |
| `apps/api/app/models` | ORM models | 32 tables. |
| `apps/api/app/cv_engine` | CV parse, ATS check, match, explain | Imports no FastAPI. Verified. |
| `apps/api/app/workers` | Celery app and 7 tasks | |
| `apps/api/alembic/versions` | 12 revisions | |
| `apps/web/app/(portal)` | Authenticated pages | Guarded client-side only. |
| `apps/web/app/(public)` | Careers site | Server-rendered, gated by a flag. |
| `apps/web/lib` | API client, permissions, helpers | |

**Status flags found while inventorying (verified):**

| File | Finding |
|---|---|
| `apps/web/components/candidates/quick-fill-card.tsx` (324 lines) | No importers (dead code) |
| `apps/web/lib/cv-autofill.test.mjs` | Not wired into any npm script |
| `apps/web/components/careers/cv-dropzone.tsx` vs `components/candidates/cv-dropzone.tsx` | Two similar components (duplication) |
| `apps/web/package.json` → `@dnd-kit/sortable` | Declared, 0 imports |
| `apps/web/.cloudflare/**`, `apps/web/.dev.vars` | Leftovers of a Cloudflare Workers / vinext experiment |
| `apps/api/app/models/user.py` → `mfa_secret` | Unused column |
| `apps/web/components/candidates/add-candidate-form.tsx` | 1,246 lines. Largest file; a refactoring candidate. |


#### `./`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `.editorconfig` | 15 | – |
| `.env.example` | 89 | – |
| `.env.production.example` | 100 | – |
| `.gitignore` | 47 | – |
| `.pre-commit-config.yaml` | 53 | – |
| `Caddyfile` | 29 | – |
| `Caddyfile.tunnel` | 35 | – |
| `Makefile` | 115 | – |
| `README.md` | 119 | – |
| `docker-compose.e2e.yml` | 150 | – |
| `docker-compose.prod.yml` | 180 | – |
| `docker-compose.yml` | 160 | – |

#### `.cursor/rules/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `backend.mdc` | 12 | – |
| `frontend.mdc` | 14 | – |
| `project.mdc` | 25 | – |

#### `.github/workflows/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `ci.yml` | 73 | – |

#### `apps/api/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `.dockerignore` | 10 | – |
| `Dockerfile` | 32 | – |
| `alembic.ini` | 45 | – |
| `pyproject.toml` | 129 | – |

#### `apps/api/alembic/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `env.py` | 53 | – |
| `script.py.mako` | 25 | – |

#### `apps/api/alembic/versions/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `20261120_0001_enable_extensions.py` | 25 | enable postgres extensions |
| `20261120_0002_auth_and_core_data_model.py` | 907 | auth and core data model |
| `20261120_0003_application_reference_seq.py` | 23 | application reference number sequence |
| `20261121_0004_phase3_to_7_tables.py` | 267 | phase 3-7 tables: notes, email, notifications, interviews, offers, audit |
| `20261123_0005_users_departments_flags.py` | 54 | must_change_password, active flags on departments/locations, candidate department |
| `20261123_0006_align_phase_3_7_tables_with_models.py` | 655 | align phase 3-7 tables with models |
| `20261123_0007_candidate_salary_fields.py` | 83 | candidate salary fields |
| `20261123_0008_interview_ratings.py` | 125 | interview ratings |
| `20261123_0009_saved_filters.py` | 68 | saved filters |
| `20261123_0010_search_filter_indexes.py` | 60 | search and filter indexes |
| `20261125_0011_orphan_storage_and_drafts.py` | 49 | orphan storage objects (drafts come in a later revision) |
| `20261125_0012_candidate_drafts.py` | 87 | candidate drafts: temporary CV staging area for the Add Candidate flow |

#### `apps/api/app/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 0 | – |
| `main.py` | 100 | – |
| `reference_data.py` | 150 | Reference data every installation needs: pipeline stages, email templates and departments. |
| `seed_demo.py` | 629 | Demo data for local development and automated tests only. |

#### `apps/api/app/cli/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 0 | – |
| `cleanup_demo.py` | 136 | Remove demo data before going live. `make cleanup-demo` runs this. |
| `init_admin.py` | 255 | Create (or reset) a portal account. `make init-admin` runs this interactively. |
| `reference_data.py` | 25 | Add any missing reference data (stages, email templates, departments). Safe to re-run. |
| `remove_user.py` | 91 | Permanently remove a portal account. `make remove-user EMAIL=a@b.com` runs this. |
| `retention.py` | 31 | Run the rejected-candidate retention job. No-op when RETENTION_REJECTED_DAYS=0. |

#### `apps/api/app/core/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 0 | – |
| `config.py` | 165 | – |
| `db.py` | 45 | – |
| `deps.py` | 128 | – |
| `errors.py` | 134 | – |
| `features.py` | 38 | Feature flags for optional modules. A disabled module answers 404, as if it did not exist. |
| `logging.py` | 48 | – |
| `middleware.py` | 171 | – |
| `net.py` | 12 | – |
| `pagination.py` | 69 | – |
| `rate_limit.py` | 27 | – |
| `redis.py` | 45 | – |
| `request_context.py` | 7 | – |
| `security.py` | 148 | – |
| `storage.py` | 105 | S3-compatible object storage (MinIO in development). |

#### `apps/api/app/cv_engine/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 22 | Pure Python CV intelligence engine (no FastAPI imports). |
| `ats_check.py` | 320 | ATS-friendliness checklist A1–A12. CV-04 / Part 8.1. |
| `explain.py` | 80 | Build match explanation JSON. CV-06 / Part 8.2. |
| `extract.py` | 129 | Text extraction from PDF/DOCX with OCR fallback. CV-02. |
| `matcher.py` | 307 | JD match scoring. CV-05 / Part 8.2. Advisory only — never rejects. |
| `parser.py` | 907 | CV parsing: section segmentation, regex, spaCy NER, experience years. CV-03. |
| `skills.py` | 208 | Skill taxonomy: canonical names, synonyms ("JS" = "JavaScript") and text scanning. |
| `types.py` | 185 | Shared types for the CV engine. No web-framework imports. |

#### `apps/api/app/cv_engine/data/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `build_taxonomy.py` | 700 | Write data/skills.json. Run from this directory: python build_taxonomy.py |
| `skills.json` | 3380 | – |

#### `apps/api/app/cv_engine/quick_fill/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 25 | Quick fill: pull candidate fields out of pasted free text (rules, dictionaries, spaCy NER). |
| `common.py` | 82 | Small helpers shared by the extractors. |
| `contact.py` | 298 | Email, phone and URL (LinkedIn / portfolio) extraction. |
| `data.py` | 173 | Loaders for the JSON rule dictionaries in `data/` (cached; read once per process). |
| `engine.py` | 180 | Quick fill entry point: free text in, normalized fields with confidence out. |
| `evaluate.py` | 182 | Scores the Quick fill engine against a hand-labelled fixture. Pure Python, no FastAPI. |
| `misc.py` | 283 | Skills, tags, source and the department / job hints. |
| `normalize.py` | 497 | Normalizers: phone, experience (years), notice period (days) and salary (amount + unit). |
| `numbers.py` | 968 | Salary (current / expected / offered CTC), negotiable, notice period and experience. |
| `person.py` | 320 | First and last name. |
| `place.py` | 672 | Current location, current company and current job title. |
| `text.py` | 430 | Text cleaning, chunking ("key: value", commas, lines) and the claimed-span bookkeeping. |
| `types.py` | 85 | Result types for Quick fill. Plain dataclasses: no FastAPI, no pydantic. |

#### `apps/api/app/cv_engine/quick_fill/data/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `first_names.json` | 6 | – |
| `locations.json` | 1229 | – |
| `rules.json` | 1410 | – |

#### `apps/api/app/models/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 59 | SQLAlchemy models. Import every model module here so Alembic autogenerate can see it. |
| `activity.py` | 31 | – |
| `base.py` | 41 | – |
| `candidate.py` | 201 | – |
| `candidate_draft.py` | 59 | Temporary upload area for the Add Candidate flow (nothing here is a candidate yet). |
| `comms.py` | 88 | Notes, email templates/logs, notifications (COMM, CAND-05, PIPE-03). |
| `compliance.py` | 46 | Audit logs and consent records (ADM-01..03). |
| `cv.py` | 86 | – |
| `enums.py` | 112 | – |
| `hiring.py` | 91 | Requisitions and offers (REQ, OFFER). |
| `interviews.py` | 113 | Interviews and scorecards (INT-01..04, INT-06). |
| `job.py` | 91 | – |
| `org_setup.py` | 50 | – |
| `organization.py` | 15 | – |
| `ratings.py` | 49 | Simple interview ratings — always available, even when ENABLE_INTERVIEWS is off. |
| `saved_filters.py` | 27 | Named saved filter sets for the candidates list (Phase 4). |
| `storage_cleanup.py` | 29 | Object-storage keys whose deletion failed and must be retried (hard-delete follow-up). |
| `user.py` | 30 | – |

#### `apps/api/app/routers/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 0 | – |
| `admin.py` | 37 | – |
| `analytics.py` | 61 | – |
| `applications.py` | 161 | – |
| `auth.py` | 145 | – |
| `candidates.py` | 336 | – |
| `comms.py` | 78 | – |
| `documents.py` | 91 | – |
| `exports.py` | 65 | HR-only PDF summary and Excel export endpoints. |
| `health.py` | 30 | – |
| `interviews.py` | 77 | – |
| `jobs.py` | 105 | – |
| `offers.py` | 71 | – |
| `org.py` | 100 | – |
| `parsed_profiles.py` | 27 | – |
| `public_jobs.py` | 65 | – |
| `ratings.py` | 75 | – |
| `requisitions.py` | 76 | – |
| `saved_filters.py` | 37 | – |
| `users.py` | 78 | – |

#### `apps/api/app/schemas/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 0 | – |
| `application.py` | 421 | – |
| `auth.py` | 36 | – |
| `candidate_actions.py` | 177 | Schemas for notes, tags, shortlist, bulk actions and full candidate edits. |
| `candidate_delete.py` | 32 | Request/response schemas for permanent candidate deletion. |
| `candidate_drafts.py` | 110 | Schemas for the Add Candidate draft area (B1) and committing a draft (B5). |
| `comms.py` | 98 | – |
| `exports.py` | 25 | Request/response schemas for HR PDF and Excel exports. |
| `health.py` | 22 | – |
| `job.py` | 208 | – |
| `linkedin.py` | 43 | LinkedIn personal-profile URL normalize + validate. |
| `org.py` | 64 | – |
| `quick_fill.py` | 38 | Request/response schemas for POST /candidates/quick-parse (extract only, nothing is stored). |
| `ratings.py` | 77 | Simple interview ratings and advisory final score. |
| `salary.py` | 57 | Salary amount + currency + unit + negotiable, used on candidates. |
| `saved_filters.py` | 17 | – |
| `user.py` | 57 | – |

#### `apps/api/app/services/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 0 | – |
| `analysis.py` | 559 | CV analysis endpoints: analysis, reprocess, corrections, rescore. CV-04..CV-10. |
| `analytics.py` | 178 | Dashboard analytics (DASH-01..04). |
| `applications.py` | 825 | – |
| `auth.py` | 264 | – |
| `bulk.py` | 56 | Bulk application actions (CAND-06). |
| `candidate_actions.py` | 449 | Notes with @mentions, tags, shortlist and bulk actions. CAND-05, CAND-06. |
| `candidate_delete.py` | 363 | Permanent (hard) candidate deletion — admin only. |
| `candidate_drafts.py` | 450 | Add Candidate draft area (B1, B5). |
| `clamav.py` | 54 | ClamAV INSTREAM scanning over TCP (clamd). Skipped when CLAMAV_HOST is unset. |
| `compliance.py` | 131 | Consent, export, anonymize, audit (ADM-01..03). |
| `cv_processing.py` | 349 | Orchestrate extract → parse → ATS → match and persist results. CV-07/08/10. |
| `cv_validation.py` | 64 | – |
| `documents.py` | 260 | – |
| `draft_cleanup.py` | 87 | Hourly clean-up of expired Add Candidate drafts (B1). Sync, because Celery workers are sync. |
| `emails.py` | 192 | Email templates, preview, send, stage triggers (COMM-01/02, PIPE-03). |
| `excel_export.py` | 140 | Build candidate Excel workbooks with openpyxl (MIT). |
| `exports.py` | 435 | HR-only candidate PDF summaries and Excel exports. Files are never stored on disk. |
| `exports_common.py` | 106 | Shared helpers for candidate PDF/Excel exports (no PII in logs or audit diffs). |
| `health.py` | 47 | – |
| `interviews.py` | 234 | Interview scheduling and scorecards (INT-01..04, INT-06). |
| `jobs.py` | 396 | – |
| `notes.py` | 116 | Candidate notes with @mentions (CAND-05). |
| `notifications.py` | 49 | In-app notifications (COMM-03). |
| `offers.py` | 191 | Offers and hired flow (OFFER-01..03, OFFER-05). |
| `org.py` | 282 | – |
| `pdf_summary.py` | 303 | Generate a one-to-two page A4 candidate summary PDF with ReportLab (BSD-3-Clause). |
| `public_jobs.py` | 95 | – |
| `quick_fill.py` | 82 | Quick fill: turn pasted text into suggested candidate fields. |
| `ratings.py` | 266 | CRUD for simple interview ratings and advisory final-score helpers. |
| `requisitions.py` | 113 | Requisitions (REQ-01..03). |
| `retention.py` | 98 | ADM-03: anonymize and soft-delete stale rejected candidates when RETENTION_REJECTED_DAYS > 0. |
| `salary.py` | 68 | Apply and read salary fields on Candidate rows. |
| `saved_filters.py` | 69 | Named saved filter sets for the candidates list. |
| `search.py` | 74 | Global search (ADM-04) — trigram-aware candidate and job lookup for Cmd+K. |
| `storage_cleanup.py` | 53 | Retry deleting object-storage keys left behind by candidate hard-deletes. |
| `users.py` | 187 | – |

#### `apps/api/app/workers/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 0 | – |
| `celery_app.py` | 53 | – |
| `tasks.py` | 98 | – |

#### `apps/api/scripts/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `eval_real_cvs.py` | 557 | Upload golden/real CVs through the API, wait for parsing, print score table. |
| `load_test_apply_and_list.py` | 138 | Light load probe for applications list and public apply (local dev). |
| `quick_fill_accuracy.py` | 38 | Quick fill accuracy report over the 50-line fixture. |

#### `apps/api/tests/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `__init__.py` | 0 | – |
| `conftest.py` | 260 | – |
| `test_accounts.py` | 144 | – |
| `test_add_candidate.py` | 134 | Phase 2: manual add candidate, salary, parse-cv, duplicates, budget badge. |
| `test_applications.py` | 192 | – |
| `test_apply.py` | 205 | – |
| `test_auth.py` | 119 | – |
| `test_candidate_actions.py` | 271 | CAND-05 notes/tags/shortlist and CAND-06 bulk actions. |
| `test_candidate_delete.py` | 354 | Permanent candidate deletion: RBAC, full cascade, audit without PII, storage + Redis. |
| `test_candidate_drafts.py` | 632 | B1/B3/B4/B5: draft area, required fields, duplicates, commit (single, multi, partial). |
| `test_cli.py` | 152 | – |
| `test_compliance_export.py` | 64 | ADM-01: subject-data export is restricted to HR / Super Admin. |
| `test_exports.py` | 311 | Candidate PDF summary and Excel export (HR admin only). |
| `test_health.py` | 60 | – |
| `test_jobs.py` | 113 | – |
| `test_linkedin_url.py` | 62 | LinkedIn personal-profile URL normalize + persistence. |
| `test_org_settings.py` | 140 | – |
| `test_production_settings.py` | 57 | Production settings refuse weak secrets and force Secure cookies. |
| `test_quick_parse_api.py` | 268 | POST /candidates/quick-parse: permissions, limits, nothing saved and no text in logs. |
| `test_ratings.py` | 113 | Simple interview ratings and advisory final score (Phase 3). |
| `test_rbac.py` | 116 | – |
| `test_saved_filters.py` | 47 | – |
| `test_search_filters.py` | 418 | Application list filters and expanded search (location, exp, CTC, ATS, rating, skills, q). |

#### `apps/api/tests/cv_engine/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `test_ats_matcher.py` | 81 | – |
| `test_autofill_confidence_gate.py` | 107 | Autofill must omit uncertain fields so wrong values are never persisted (CV-03). |
| `test_extract_parser.py` | 143 | – |
| `test_parser_field_mapping.py` | 329 | Regression: CV section/identity mapping must not put Summary/Projects into Name/Location. |
| `test_quick_fill_accuracy.py` | 44 | Regression floors for the hand-labelled fixtures (see scripts/quick_fill_accuracy.py). |
| `test_quick_fill_extractors.py` | 557 | Quick fill extractors, one table of varied examples per field. |
| `test_quick_fill_input_cleaning.py` | 65 | Chatbot input cleaning: noise is removed, meaning and field mapping are preserved. |
| `test_quick_fill_normalize.py` | 250 | Quick fill normalizers: phone, experience (years), notice (days) and salary. |
| `test_quick_fill_styles.py` | 179 | Input styles added after the first accuracy run: sentences, emoji separators, labels without a |
| `test_quick_fill_text_fields.py` | 633 | Quick fill: names, location, company, title, skills, source, tags and hints. |
| `test_skills.py` | 34 | – |

#### `apps/api/tests/cv_engine/fixtures/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `quick_fill_50.jsonl` | 50 | – |
| `quick_fill_holdout_20.jsonl` | 20 | – |

#### `apps/api/tests/golden/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `build_department_cvs.py` | 239 | Build synthetic golden CVs (PDF/DOCX) for 9 departments, OCR, and two-column fixtures. |
| `build_sample_files.py` | 42 | Convert golden .txt CVs into PDF and DOCX samples. |
| `compare_pdf_backends.py` | 109 | Score each available PDF text backend against the golden labels. |
| `report_department_accuracy.py` | 119 | Parse department golden CVs and score them against same-department job specs. |
| `report_precision_recall.py` | 70 | Report parser precision/recall against golden labels. CV-03 quality harness. |

#### `apps/api/tests/golden/cvs/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `cv01_backend.docx` | 302 | – |
| `cv01_backend.pdf` | bin | – |
| `cv01_backend.txt` | 29 | – |
| `cv02_frontend.docx` | 294 | – |
| `cv02_frontend.pdf` | bin | – |
| `cv02_frontend.txt` | 23 | – |
| `cv03_data.docx` | 294 | – |
| `cv03_data.pdf` | bin | – |
| `cv03_data.txt` | 30 | – |
| `cv04_devops.docx` | 296 | – |
| `cv04_devops.pdf` | bin | – |
| `cv04_devops.txt` | 28 | – |
| `cv05_fullstack.docx` | 293 | – |
| `cv05_fullstack.pdf` | bin | – |
| `cv05_fullstack.txt` | 25 | – |

#### `apps/api/tests/golden/departments/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `ACCURACY.md` | 22 | – |
| `android.docx` | 295 | – |
| `android.pdf` | bin | – |
| `android.txt` | 25 | – |
| `content_writing.docx` | 294 | – |
| `content_writing.pdf` | bin | – |
| `content_writing.txt` | 25 | – |
| `flutter.docx` | 296 | – |
| `flutter.pdf` | bin | – |
| `flutter.txt` | 25 | – |
| `ios.docx` | 299 | – |
| `ios.pdf` | bin | – |
| `ios.txt` | 25 | – |
| `ppc.docx` | 297 | – |
| `ppc.pdf` | bin | – |
| `ppc.txt` | 25 | – |
| `project_manager.docx` | 294 | – |
| `project_manager.pdf` | bin | – |
| `project_manager.txt` | 25 | – |
| `quality_analyst.docx` | 294 | – |
| `quality_analyst.pdf` | bin | – |
| `quality_analyst.txt` | 25 | – |
| `scanned_unusual.pdf` | bin | – |
| `shopify.docx` | 298 | – |
| `shopify.pdf` | bin | – |
| `shopify.txt` | 25 | – |
| `two_column_shopify.pdf` | bin | – |
| `unusual_dates.docx` | 295 | – |
| `unusual_dates.pdf` | bin | – |
| `unusual_dates.txt` | 20 | – |
| `ux_design.docx` | 298 | – |
| `ux_design.pdf` | bin | – |
| `ux_design.txt` | 25 | – |

#### `apps/api/tests/golden/labels/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `cv01_backend.json` | 6 | – |
| `cv02_frontend.json` | 6 | – |
| `cv03_data.json` | 6 | – |
| `cv04_devops.json` | 6 | – |
| `cv05_fullstack.json` | 6 | – |

#### `apps/api/tests/golden/real/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `BEFORE_AFTER.md` | 23 | – |
| `DEPARTMENT_ACCURACY.md` | 632 | – |
| `cv01_backend.pdf` | bin | – |
| `cv02_frontend.pdf` | bin | – |
| `cv03_data.pdf` | bin | – |
| `cv04_devops.pdf` | bin | – |
| `cv05_fullstack.pdf` | bin | – |

#### `apps/web/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `.dev.vars` | 5 | – |
| `.dockerignore` | 5 | – |
| `.eslintrc.json` | 11 | – |
| `.gitignore` | 4 | – |
| `.npmrc` | 2 | – |
| `.prettierignore` | 5 | – |
| `.prettierrc` | 8 | – |
| `Dockerfile` | 34 | – |
| `components.json` | 21 | – |
| `next-env.d.ts` | 5 | / <reference types="next" /> |
| `next.config.mjs` | 18 | @type {import('next').NextConfig} |
| `package-lock.json` | 8247 | – |
| `package.json` | 61 | – |
| `playwright.config.ts` | 35 | – |
| `postcss.config.mjs` | 9 | @type {import('postcss-load-config').Config} |
| `tailwind.config.ts` | 123 | – |
| `tsconfig.json` | 27 | – |

#### `apps/web/.vinext/cache/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `.rscinfo` | 1 | – |

#### `apps/web/.vinext/dev/cache/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `.rscinfo` | 1 | – |

#### `apps/web/app/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `globals.css` | 308 | – |
| `layout.tsx` | 34 | – |
| `providers.tsx` | 43 | – |

#### `apps/web/app/(auth)/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `layout.tsx` | 33 | – |

#### `apps/web/app/(auth)/change-password/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 56 | – |

#### `apps/web/app/(auth)/forgot-password/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 93 | – |

#### `apps/web/app/(auth)/login/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 150 | – |

#### `apps/web/app/(auth)/reset-password/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 100 | – |

#### `apps/web/app/(portal)/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `layout.tsx` | 94 | – |

#### `apps/web/app/(portal)/candidates/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 280 | – |

#### `apps/web/app/(portal)/candidates/[id]/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 209 | – |

#### `apps/web/app/(portal)/candidates/compare/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 115 | – |

#### `apps/web/app/(portal)/candidates/new/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 58 | – |

#### `apps/web/app/(portal)/dashboard/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 442 | – |

#### `apps/web/app/(portal)/jobs/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 225 | – |

#### `apps/web/app/(portal)/jobs/[id]/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 171 | – |

#### `apps/web/app/(portal)/jobs/[id]/edit/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 82 | – |

#### `apps/web/app/(portal)/jobs/new/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 31 | – |

#### `apps/web/app/(portal)/settings/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `layout.tsx` | 53 | – |
| `page.tsx` | 16 | – |

#### `apps/web/app/(portal)/settings/account/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 41 | – |

#### `apps/web/app/(portal)/settings/departments/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 119 | – |

#### `apps/web/app/(portal)/settings/organization/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 201 | – |

#### `apps/web/app/(portal)/settings/scoring/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 115 | – |

#### `apps/web/app/(portal)/settings/users/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 292 | – |

#### `apps/web/app/(public)/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `layout.tsx` | 34 | – |
| `page.tsx` | 6 | – |

#### `apps/web/app/(public)/careers/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `error.tsx` | 11 | – |
| `layout.tsx` | 20 | – |
| `loading.tsx` | 19 | – |
| `page.tsx` | 82 | – |

#### `apps/web/app/(public)/careers/[slug]/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `not-found.tsx` | 22 | – |
| `page.tsx` | 154 | – |

#### `apps/web/app/(public)/careers/[slug]/applied/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 57 | – |

#### `apps/web/app/(public)/careers/[slug]/apply/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `page.tsx` | 44 | – |

#### `apps/web/components/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `brand.tsx` | 50 | – |
| `command-palette.tsx` | 254 | – |
| `confirm-dialog.tsx` | 52 | – |
| `data-table.tsx` | 237 | – |
| `days-in-stage-badge.tsx` | 19 | – |
| `empty-state.tsx` | 30 | – |
| `error-state.tsx` | 42 | – |
| `filter-chips.tsx` | 48 | – |
| `form-alert.tsx` | 29 | – |
| `new-password-fields.tsx` | 85 | – |
| `password-field.tsx` | 38 | – |
| `score-ring.tsx` | 72 | – |
| `skill-chips.tsx` | 198 | – |
| `stage-badge.tsx` | 23 | – |
| `status-badge.tsx` | 31 | – |
| `theme-toggle.tsx` | 37 | – |

#### `apps/web/components/candidates/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `activity-timeline.tsx` | 79 | – |
| `add-candidate-form.tsx` | 1246 | – |
| `anonymize-candidate-dialog.tsx` | 61 | – |
| `budget-badge.tsx` | 25 | – |
| `bulk-actions-bar.tsx` | 222 | – |
| `candidate-drawer.tsx` | 200 | – |
| `candidate-edit-dialog.tsx` | 316 | – |
| `candidate-filters.tsx` | 724 | – |
| `candidate-form-schema.ts` | 253 | – |
| `candidate-overview.tsx` | 227 | – |
| `candidate-profile-header.tsx` | 255 | – |
| `candidate-tags-editor.tsx` | 102 | – |
| `candidates-table.tsx` | 137 | – |
| `cv-dropzone.tsx` | 148 | – |
| `cv-viewer.tsx` | 193 | – |
| `delete-candidate-dialog.tsx` | 134 | – |
| `email-composer.tsx` | 184 | – |
| `final-score-panel.tsx` | 97 | – |
| `interview-ratings.tsx` | 454 | – |
| `match-analysis.tsx` | 523 | – |
| `notes-panel.tsx` | 181 | – |
| `pdf-export-dialog.tsx` | 122 | – |
| `pipeline-board.tsx` | 300 | – |
| `pipeline-card.tsx` | 128 | – |
| `pipeline-table.tsx` | 107 | – |
| `quick-fill-card.tsx` | 324 | – |
| `quick-fill-chatbot.tsx` | 431 | – |
| `quick-fill-context.tsx` | 65 | – |
| `quick-fill-preview.tsx` | 402 | – |
| `reject-dialog.tsx` | 81 | – |
| `salary-fields.tsx` | 91 | – |
| `score-metric.tsx` | 32 | – |

#### `apps/web/components/careers/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `apply-form.tsx` | 543 | – |
| `careers-filters.tsx` | 110 | – |
| `cv-dropzone.tsx` | 124 | – |
| `job-card.tsx` | 49 | – |

#### `apps/web/components/jobs/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `job-details.tsx` | 137 | – |
| `job-filters.tsx` | 166 | – |
| `job-form.tsx` | 793 | – |

#### `apps/web/components/layout/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `app-sidebar.tsx` | 61 | – |
| `breadcrumbs.tsx` | 36 | – |
| `sidebar-nav.tsx` | 78 | – |
| `top-bar.tsx` | 162 | – |

#### `apps/web/components/settings/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `admin-only.tsx` | 23 | – |
| `change-password-form.tsx` | 78 | – |
| `lookup-manager.tsx` | 185 | – |
| `temporary-password-dialog.tsx` | 70 | – |
| `user-dialog.tsx` | 138 | – |

#### `apps/web/components/ui/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `badge.tsx` | 34 | – |
| `button.tsx` | 55 | – |
| `card.tsx` | 58 | – |
| `dialog.tsx` | 101 | – |
| `dropdown-menu.tsx` | 75 | – |
| `input.tsx` | 20 | – |
| `label.tsx` | 19 | – |
| `popover.tsx` | 31 | – |
| `select.tsx` | 29 | – |
| `sheet.tsx` | 123 | – |
| `skeleton.tsx` | 17 | – |
| `table.tsx` | 64 | – |
| `tabs.tsx` | 52 | – |
| `textarea.tsx` | 20 | – |

#### `apps/web/e2e/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `accounts.spec.ts` | 75 | – |
| `candidate-delete.spec.ts` | 58 | – |
| `candidate-drafts.spec.ts` | 249 | – |
| `features.spec.ts` | 251 | – |
| `final-screenshots.spec.ts` | 78 | – |
| `hiring-flow.spec.ts` | 109 | – |
| `portal-flows.spec.ts` | 584 | – |
| `quick-fill.spec.ts` | 261 | – |
| `screenshots.spec.ts` | 70 | – |

#### `apps/web/e2e/fixtures/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `cv01_backend.pdf` | bin | – |
| `cv02.pdf` | bin | – |
| `cv02_frontend.pdf` | bin | – |
| `cv03.pdf` | bin | – |
| `wrong-type.exe` | 1 | – |

#### `apps/web/e2e/helpers/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `auth.ts` | 32 | – |
| `paths.ts` | 9 | – |

#### `apps/web/hooks/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `.gitkeep` | 0 | – |
| `use-applications.ts` | 161 | – |
| `use-auth.tsx` | 72 | – |
| `use-candidates.ts` | 74 | – |
| `use-config.ts` | 34 | – |
| `use-jobs.ts` | 97 | – |
| `use-lookups.ts` | 23 | – |
| `use-notifications.ts` | 35 | – |
| `use-quick-parse.ts` | 16 | – |
| `use-ratings.ts` | 55 | – |
| `use-saved-filters.ts` | 48 | – |

#### `apps/web/lib/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `api.ts` | 600 | – |
| `candidate-filters.ts` | 228 | – |
| `cv-autofill.test.mjs` | 121 | * Lightweight Node regression checks for CV autofill field mapping. Run: node --experimental-strip-types lib/c |
| `cv-autofill.ts` | 53 | * Map CV parse results onto candidate form fields by field identity (named keys), never by position. Values be |
| `labels.ts` | 128 | – |
| `linkedin.ts` | 57 | LinkedIn personal-profile URL normalize + validate (mirrors API). |
| `password.ts` | 34 | Mirrors app/core/security.py password_problems(); the API is the source of truth. |
| `permissions.ts` | 20 | – |
| `quick-fill-apply.ts` | 141 | – |
| `quick-fill-candidate.ts` | 309 | * Turns a Quick fill parse result into create FormData / patch body for the chatbot "Add" action. |
| `quick-fill.ts` | 647 | – |
| `salary.ts` | 60 | – |
| `server-api.ts` | 60 | – |
| `utils.ts` | 6 | – |

#### `apps/web/public/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `.gitkeep` | 0 | – |

#### `apps/web/public/brand/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `apple-touch-icon.png` | bin | – |
| `ca-plus-tech-mark-source.jpg` | bin | – |
| `ca-plus-tech-mark.png` | bin | – |
| `ca-plus-tech-mark.svg` | 34 | – |
| `favicon-32.png` | bin | – |

#### `apps/web/types/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `api.ts` | 941 | – |

#### `docs/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `AUDIT.md` | 76 | – |
| `BACKUP-RESTORE.md` | 86 | – |
| `CLOUDFLARE-TUNNEL-SETUP.md` | 125 | – |
| `DEPLOY.md` | 155 | – |
| `FINAL-CHECK.md` | 139 | – |
| `GO-LIVE-CHECKLIST.md` | 67 | – |
| `HOSTING-RELIABILITY.md` | 64 | – |
| `HR Recruitment Portal (ATS) — Specification Pack.pdf` | bin | – |
| `LICENSES.md` | 112 | – |
| `LOCAL-DOCKER-SETUP.md` | 58 | – |
| `PRODUCTION-DEPLOYMENT.md` | 101 | – |
| `PROGRESS.md` | 148 | – |
| `SECURITY-CHECKLIST.md` | 65 | – |
| `SPEC.md` | 981 | – |
| `USER-GUIDE.md` | 195 | – |
| `api.md` | 75 | – |
| `cv-engine.md` | 119 | – |
| `data-model.md` | 65 | – |
| `requirements.md` | 151 | – |
| `security-review.md` | 52 | – |
| `ui.md` | 79 | – |

#### `scripts/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `backup.sh` | 86 | – |
| `generate-secrets.sh` | 29 | – |
| `restore.sh` | 104 | – |

#### `scripts/macos/`

| File | Lines | Purpose (from file header; `–` = none) |
|---|---:|---|
| `apply-branding.sh` | 52 | – |
| `com.hrportal.cloudflared.plist.template` | 36 | – |
| `stack.sh` | 47 | – |
| `tunnel-service.sh` | 105 | – |

---

## 6. Frontend Architecture

### 6.1 Routing

Next.js 14 App Router with three route groups:

| Group | Pages |
|---|---|
| `(auth)` | `/login`, `/forgot-password`, `/reset-password`, `/change-password` |
| `(portal)` | `/dashboard`, `/jobs`, `/jobs/new`, `/jobs/[id]`, `/jobs/[id]/edit`, `/candidates`, `/candidates/new`, `/candidates/[id]`, `/candidates/compare`, `/settings/{account,departments,organization,scoring,users}` |
| `(public)` | `/careers`, `/careers/[slug]`, `/careers/[slug]/apply`, `/careers/[slug]/applied`. These return 404 unless `public_careers` is enabled. |

`/` redirects to `/dashboard`.

### 6.2 State management and data fetching

- **Server state:** TanStack Query. The client has `staleTime` 30 s, `retry` 1 and no refetch on window focus (`app/providers.tsx`). Notifications poll every 30 s.
- **Client state:** React state and context for auth (`hooks/use-auth`) and quick-fill (`quick-fill-context.tsx`). There is no global store such as Redux or Zustand.
- **Server rendering:** only the public careers pages and the layout metadata fetch on the server. They use `lib/server-api.ts` with `cache: "no-store"` and fall back to a "all modules off" config if the API is unreachable.

### 6.3 API communication

- One typed client: `apps/web/lib/api.ts` (about 600 lines).
- `API_URL` comes from `NEXT_PUBLIC_API_URL`, which is **baked in at build time**. The browser calls same-origin `/api/v1/*`.
- In development, `next.config.mjs` rewrites `/api/v1/*` and `/health` to `INTERNAL_API_URL`. In production, Caddy does the routing.
- A 401 triggers a single-flight `refreshSession` and then one retry.
- 90 distinct frontend calls map to backend routes. **No frontend call lacks a backend route.**

### 6.4 Authentication handling

- The access token lives **in memory only**. A page reload re-acquires it through `/auth/refresh`.
- The refresh token is an httpOnly cookie with `path=/api/v1/auth`, `SameSite=Lax` and `Secure` (forced on in production).
- Route protection is **client-side only**: `app/(portal)/layout.tsx` redirects unauthenticated users. There is no Next middleware, so protected HTML shells are served before the guard runs. They contain no data, because data requires a token.
- `must_change_password` forces `/change-password`. The `?next=` parameter is validated as a same-site relative path (`safeNext`).

### 6.5 Components and design system

- shadcn/ui-style primitives in `components/ui/` (Radix).
- Feature components under `components/{candidates,jobs,careers,layout,settings}`.
- Light and dark themes through `next-themes` and CSS variables. Score colours are always paired with a number and an icon, per `.cursor/rules/frontend.mdc`.

### 6.6 Frontend observations

| Item | Detail | Confidence |
|---|---|---|
| No CSP or security headers from Next | Only Caddy adds headers (prod Caddyfile). The tunnel Caddyfile adds none. | Verified |
| `email-composer.tsx` `htmlToPlain` assigns `el.innerHTML = html` on a detached element | DOM-XSS sink pattern. The input is template `body_html`, which has no UI to create it (API only). Not exploitable from the shipped UI. | Verified |
| `portfolio_url` / `linkedin_url` rendered as `href` | Both validated server-side (`candidate_actions._portfolio`, `schemas/application.py`). CV-derived links must start with `http` (`cv_processing.py`). No `javascript:` path found. | Verified |
| Org logo rendered via `<img src=data:…>` | Server accepts PNG/JPEG/WebP only, ≤256 KB. | Verified |
| `localStorage` | Only `removeItem` of an old add-candidate draft key remains; nothing is written. | Verified |
| No `dangerouslySetInnerHTML` use found | Verified by search | Verified |
| Accessibility | No dedicated a11y tooling or automated a11y tests (only whatever `eslint-config-next` bundles). Labels exist on the login form. Real-world conformance (WCAG contrast 4.5:1 per project rule) was not measured. | Verified (tooling) / Unable to verify (conformance) |

---

## 7. Backend Architecture

### 7.1 Application assembly (`app/main.py`)

`create_app()` builds the FastAPI app, registers exception handlers (standard envelope `{error:{code,message,details}}` through `AppError`), and registers middleware in this order, outermost first:

1. `RequestIDMiddleware`, which adds an `X-Request-ID` and binds it to log context.
2. `CORSMiddleware`, restricted to `CORS_ORIGINS`, with credentials.
3. `RateLimitMiddleware`, a global 300 requests per minute per IP, fixed window in Redis. **It fails open if Redis is down.**
4. `SecurityHeadersMiddleware`.
5. `DisabledFeatureMiddleware`, which returns 404 for disabled modules.

Routers: `health, auth, users, org, jobs, applications, candidates, documents, parsed_profiles, comms, ratings, saved_filters, analytics, exports, admin, admin.audit_router` are always on. `public_jobs`, `interviews`, `offers` and `requisitions` are included with a `feature_required(flag)` dependency.

### 7.2 Layering

`router → service → model`. Routers declare auth dependencies and Pydantic models, then delegate to a service function. Spot checks found no business logic in routers. Services receive `(session, user, …)` and enforce record-level access. They commit explicitly.

### 7.3 Authentication and authorization (verified)

| Mechanism | Detail |
|---|---|
| Password hashing | argon2-cffi `PasswordHasher` with **library defaults**. Policy: ≥12 characters and 3 of 4 character classes. |
| Access token | JWT HS256, 15 min. Claims carry the user id; the role is **re-read from the DB**. |
| Refresh token | JWT, 7 days, **rotated** on use. The old `jti` is stored in Redis as `auth:revoked:{jti}`. Refresh and reset tokens embed a **password fingerprint**, so a password change invalidates them. |
| Download token | JWT of type `download`, 300 s, used as `?token=` on `/documents/{id}/content`. |
| Lockout | 5 failures → 15 min lock. Login rate limit 30 per 15 min per IP. Forgot-password limit 5 per hour per IP. |
| User enumeration | Unknown email runs a dummy hash verify. Forgot-password returns the same 202 message either way. |
| RBAC | `CurrentUser` (any active user), role-alias dependencies built from `require_roles(...)`, `AdminUser`. |
| Record-level access | `scope_jobs_query`, `job_access_clause`, `ensure_job_access`. Editors see all org jobs. Hiring managers and interviewers see jobs where they are on `job_team`. Failures return **404**, not 403. |
| MFA | Not implemented. |

### 7.4 Services of note

- **`applications.py`**: public apply (upsert candidate by email, create application, store CV, enqueue processing), stage moves with a mandatory rejection reason, kanban board, and applications list.
- **`cv_processing.py`**: the Celery body. Extract → parse → ATS check → fill empty candidate fields → score all the candidate's applications → write `ActivityLog`.
- **`candidate_delete.py`**: hard delete with Celery task revocation and a Redis tombstone set `cv:deleted_candidates`.
- **`compliance.py`**: export, anonymize and `write_audit`.
- **`retention.py`**, **`storage_cleanup.py`**, **`draft_cleanup.py`**: scheduled maintenance.
- **`quick_fill.py`**: pasted-text extractor. Admin only, 2,000 characters, 30 requests per minute per user, no text stored or logged.

### 7.5 Logging and error handling

JSON structured logs with the request ID. Error responses never include stack traces (verified in `core/errors.py` handlers). The logs appear not to include candidate PII. Grep of `logger.*` calls found only IDs and error types. This was not verified at runtime.

### 7.6 CLI utilities (`app/cli`)

`init_admin` (interactive or file-based password, generated passwords are shown only on request), `reference_data` (idempotent stages, templates, departments), `remove_user`, `retention` (manual run of the retention job) and `cleanup_demo` (deletes demo rows and resets the application reference sequence). They are called through `make init-admin`, `make reference-data` and similar targets. `apps/api/scripts/` holds three developer utilities (`eval_real_cvs.py`, `quick_fill_accuracy.py`, `load_test_apply_and_list.py`) that are not part of the runtime.

---

## 8. API Documentation

### 8.1 Conventions (verified)

| Topic | Behaviour |
|---|---|
| Base path | `/api/v1/…`. `GET /health` is un-prefixed. |
| Auth | `Authorization: Bearer <access JWT>`. The refresh token is an httpOnly cookie scoped to `/api/v1/auth`. |
| Errors | `{ "error": { "code": str, "message": str, "details": any } }`. HTTP status is meaningful. Validation errors are normalized into the same envelope. |
| Pagination | `page`, `page_size` → `{items,total,page,page_size}`. |
| Disabled modules | 404 (middleware). |
| Cross-record access | 404, not 403. |
| Rate limits | global 300/min/IP; login 30/15 min/IP; forgot-password 5/h/IP; public apply 5/h/IP; quick-parse 30/min/user. |
| Uploads | CV: PDF or DOCX, ≤5 MB, magic-byte validated. Logo: PNG/JPEG/WebP ≤256 KB. |
| OpenAPI | `FastAPI(...)` is not given `docs_url=None`, so `/docs`, `/redoc` and `/openapi.json` exist on the API container. In the shipped Caddyfiles only `/api/v1/*` and `/health` are routed to the API, so these paths are **not reachable through the proxy** (inferred from the Caddyfile; not tested). |

**Auth labels used in the table below**

| Label | Meaning |
|---|---|
| Public | No token needed |
| Any active user | `CurrentUser`: any of the 5 roles. Rejects `must_change_password` accounts. |
| Authenticated (incl. must-change-pw) | `AuthenticatedUser`: a valid token, even before a forced password change |
| Optional user | Token optional (the document-content route also accepts `?token=` download token) |
| Roles: a/b/c | Role-restricted through `require_roles`. "Editor" = super_admin/hr_admin/recruiter. |
| Admin | super_admin / hr_admin |
| `audit_ui` | Also requires `ENABLE_AUDIT_UI` |

Optional modules: all routes in `public_jobs` need `ENABLE_PUBLIC_CAREERS`. `interviews`, `offers` and `requisitions` need their own flags.

### 8.2 Endpoint inventory (110 endpoints, machine-extracted from the routers by AST)

Columns: router module · method and path · auth · request inputs (body models, path/query/file params) · response model · explicit status code · service function called (the DB work happens there).

| Router | Method + path | Auth | Request inputs | Response model | Status | Service call |
|---|---|---|---|---|---|---|
| admin | `GET /api/v1/candidates/{candidate_id}/export` | Admin (super_admin/hr_admin) | candidate_id | – | – | `compliance_service.export_candidate` |
| admin | `POST /api/v1/candidates/{candidate_id}/anonymize` | Admin (super_admin/hr_admin) | candidate_id | – | – | `compliance_service.anonymize_candidate` |
| admin | `GET /api/v1/audit-logs` | Admin (super_admin/hr_admin) audit_ui | – | – | – | `compliance_service.list_audit_logs` |
| analytics | `GET /api/v1/analytics/overview` | Any active user | date | None, date | None | – | – | `analytics_service.overview` |
| analytics | `GET /api/v1/analytics/funnel` | Any active user | – | – | – | `analytics_service.funnel` |
| analytics | `GET /api/v1/analytics/sources` | Any active user | – | – | – | `analytics_service.sources` |
| analytics | `GET /api/v1/analytics/applications-over-time` | Any active user | q:days | – | – | `analytics_service.applications_over_time` |
| analytics | `GET /api/v1/analytics/export` | Any active user | – | – | – | `analytics_service.export_csv` |
| analytics | `GET /api/v1/search` | Any active user | q:q | – | – | `search_service.global_search` |
| applications | `GET /api/v1/applications/stages` | Any active user | – | list[StageRef] | – | `applications_service.list_pipeline_stages` |
| applications | `GET /api/v1/applications` | Any active user | page params, filters | Page[ApplicationListItem] | – | `applications_service.list_applications` |
| applications | `POST /api/v1/applications/bulk-action` | Roles: super_admin/hr_admin/recruiter | BulkActionRequest | BulkActionResult | – | `actions_service.bulk_action` |
| applications | `GET /api/v1/applications/{application_id}` | Any active user | application_id | ApplicationOut | – | `applications_service.get_application` |
| applications | `PATCH /api/v1/applications/{application_id}/stage` | Roles: super_admin/hr_admin/recruiter | application_id, StagePatch | ApplicationOut | – | `applications_service.move_stage` |
| applications | `GET /api/v1/applications/{application_id}/analysis` | Any active user | application_id | AnalysisOut | – | `analysis_service.get_analysis` |
| applications | `POST /api/v1/applications/{application_id}/shortlist` | Roles: super_admin/hr_admin/recruiter | application_id, ShortlistPatch | None | ShortlistOut | – | `actions_service.set_shortlist` |
| auth | `POST /api/v1/auth/login` | Public | LoginRequest | TokenResponse | – | `auth_service.issue_tokens` |
| auth | `POST /api/v1/auth/refresh` | Public | RefreshCookie | TokenResponse | – | `auth_service.refresh` |
| auth | `POST /api/v1/auth/logout` | Public | RefreshCookie | – | status.HTTP_204_NO_CONTENT | `auth_service.logout` |
| auth | `POST /api/v1/auth/forgot-password` | Public | ForgotPasswordRequest | MessageResponse | status.HTTP_202_ACCEPTED | `auth_service.request_password_reset` |
| auth | `POST /api/v1/auth/reset-password` | Public | ResetPasswordRequest | MessageResponse | – | `auth_service.reset_password` |
| auth | `POST /api/v1/auth/change-password` | Authenticated (incl. must-change-pw) | ChangePasswordRequest | TokenResponse | – | `auth_service.issue_tokens` |
| auth | `GET /api/v1/auth/me` | Authenticated (incl. must-change-pw) | – | UserOut | – | `me` |
| candidates | `POST /api/v1/candidates/parse-cv` | Roles: super_admin/hr_admin/recruiter | file:cv | CvParseOut | – | `analysis_service.parse_cv_preview` |
| candidates | `POST /api/v1/candidates/quick-parse` | Admin (super_admin/hr_admin) | QuickParseIn | QuickParseOut | – | `quick_fill_service.quick_parse` |
| candidates | `POST /api/v1/candidates/drafts` | Roles: super_admin/hr_admin/recruiter | – | DraftOut | status.HTTP_201_CREATED | `drafts_service.create_draft` |
| candidates | `POST /api/v1/candidates/drafts/{draft_id}/files` | Roles: super_admin/hr_admin/recruiter | draft_id, file:cv | DraftFileUploadOut | status.HTTP_201_CREATED | `drafts_service.upload_draft_file` |
| candidates | `DELETE /api/v1/candidates/drafts/{draft_id}` | Roles: super_admin/hr_admin/recruiter | draft_id | DraftDeleteOut | – | `drafts_service.delete_draft` |
| candidates | `POST /api/v1/candidates/drafts/{draft_id}/commit` | Roles: super_admin/hr_admin/recruiter | draft_id, DraftCommitIn | DraftCommitOut | – | `drafts_service.commit_draft` |
| candidates | `GET /api/v1/candidates/duplicates` | Roles: super_admin/hr_admin/recruiter | q:email, q:phone | DuplicateCheckOut | – | `analysis_service.find_duplicates` |
| candidates | `GET /api/v1/candidates/{candidate_id}/timeline` | Any active user | candidate_id | list[TimelineEntry] | – | `applications_service.candidate_timeline` |
| candidates | `GET /api/v1/candidates/{candidate_id}/notes` | Any active user | candidate_id | list[NoteOut] | – | `actions_service.list_notes` |
| candidates | `POST /api/v1/candidates/{candidate_id}/notes` | Any active user | candidate_id, NoteCreate | NoteOut | status.HTTP_201_CREATED | `actions_service.create_note` |
| candidates | `POST /api/v1/candidates/bulk-delete` | Admin (super_admin/hr_admin) | BulkCandidateDeleteRequest | BulkCandidateDeleteOut | – | `delete_service.hard_delete_candidates` |
| candidates | `DELETE /api/v1/candidates/{candidate_id}` | Admin (super_admin/hr_admin) | candidate_id | CandidateDeleteOut | – | `delete_service.hard_delete_candidate` |
| candidates | `PATCH /api/v1/candidates/{candidate_id}` | Roles: super_admin/hr_admin/recruiter | candidate_id, CandidatePatch | CandidateOut | – | `actions_service.update_candidate` |
| candidates | `POST /api/v1/candidates/{candidate_id}/documents` | Roles: super_admin/hr_admin/recruiter | candidate_id, file:file, doc_type, application_id | DocumentOut | status.HTTP_201_CREATED | `documents_service.upload_candidate_document` |
| candidates | `POST /api/v1/candidates` | Roles: super_admin/hr_admin/recruiter | first_name, last_name, email, phone, current_location, current_company, current_title, total_experience_years, notice_period_days, linkedin_url, portfolio_url, department_id, job_id, source, tags, current_ctc_amount, current_ctc_currency, current_ctc_unit, current_ctc_negotiable, expected_ctc_amount, expected_ctc_currency, expected_ctc_unit, expected_ctc_negotiable, offered_ctc_amount, offered_ctc_currency, offered_ctc_unit, offered_ctc_negotiable, file:cv | ManualCandidateResult | status.HTTP_201_CREATED | `analysis_service.create_manual_candidate` |
| comms | `GET /api/v1/email-templates` | Any active user | – | list[EmailTemplateOut] | – | `emails_service.list_templates` |
| comms | `POST /api/v1/email-templates` | Roles: super_admin/hr_admin/recruiter | EmailTemplateIn | EmailTemplateOut | – | `emails_service.upsert_template` |
| comms | `POST /api/v1/emails/preview` | Any active user | EmailPreviewIn | EmailPreviewOut | – | `emails_service.preview` |
| comms | `POST /api/v1/emails/send` | Roles: super_admin/hr_admin/recruiter | EmailSendIn | EmailLogOut | – | `emails_service.send_candidate_email` |
| comms | `GET /api/v1/candidates/{candidate_id}/emails` | Any active user | candidate_id | list[EmailLogOut] | – | `emails_service.list_candidate_emails` |
| comms | `GET /api/v1/notifications` | Any active user | q:unread_only | list[NotificationOut] | – | `notifications_service.list_notifications` |
| comms | `PATCH /api/v1/notifications/{notification_id}/read` | Any active user | notification_id | NotificationOut | – | `notifications_service.mark_read` |
| comms | `POST /api/v1/notifications/read-all` | Any active user | – | – | – | `notifications_service.mark_all_read` |
| documents | `GET /api/v1/documents/{document_id}/download-url` | Any active user | document_id | DownloadUrlOut | – | `documents_service.get_download_url` |
| documents | `GET /api/v1/documents/{document_id}/content` | Optional user | document_id, q:token | – | – | `documents_service.get_document_content` |
| documents | `POST /api/v1/documents/{document_id}/reprocess` | Roles: super_admin/hr_admin/recruiter/hiring_manager | document_id | ReprocessOut | – | `analysis_service.reprocess_document` |
| documents | `PATCH /api/v1/documents/{document_id}` | Roles: super_admin/hr_admin/recruiter | document_id, DocumentRenameIn | DocumentOut | – | `documents_service.rename_document` |
| documents | `DELETE /api/v1/documents/{document_id}` | Roles: super_admin/hr_admin/recruiter | document_id | – | status.HTTP_204_NO_CONTENT | `documents_service.delete_document` |
| exports | `POST /api/v1/exports/pdf-summaries` | Admin (super_admin/hr_admin) | PdfSummaryRequest | – | – | `exports_service.export_pdf_summaries` |
| exports | `GET /api/v1/exports/excel` | Admin (super_admin/hr_admin) | filters, q:sort, q:application_ids | – | – | `exports_service.export_excel` |
| health | `GET /health` | Public | – | HealthResponse | – | `health_service.get_health` |
| interviews | `POST /api/v1/interviews` | Roles: super_admin/hr_admin/recruiter | InterviewCreate | – | – | `interviews_service.create_interview` |
| interviews | `GET /api/v1/interviews/mine` | Any active user | – | – | – | `interviews_service.my_interviews` |
| interviews | `POST /api/v1/interviews/{interview_id}/scorecard` | Any active user | interview_id, ScorecardIn | – | – | `interviews_service.submit_scorecard` |
| jobs | `GET /api/v1/jobs` | Any active user | page params, filters | Page[JobListItem] | – | `jobs_service.list_jobs` |
| jobs | `POST /api/v1/jobs` | Roles: super_admin/hr_admin/recruiter | JobCreate | JobOut | status.HTTP_201_CREATED | `jobs_service.create_job` |
| jobs | `GET /api/v1/jobs/{job_id}` | Any active user | job_id | JobOut | – | `jobs_service.get_job` |
| jobs | `GET /api/v1/jobs/{job_id}/board` | Any active user | job_id | BoardOut | – | `applications_service.get_board` |
| jobs | `PATCH /api/v1/jobs/{job_id}` | Roles: super_admin/hr_admin/recruiter | job_id, JobUpdate | JobOut | – | `jobs_service.update_job` |
| jobs | `POST /api/v1/jobs/{job_id}/publish` | Roles: super_admin/hr_admin/recruiter | job_id | JobOut | – | `jobs_service.publish_job` |
| jobs | `POST /api/v1/jobs/{job_id}/close` | Roles: super_admin/hr_admin/recruiter | job_id | JobOut | – | `jobs_service.close_job` |
| jobs | `PUT /api/v1/jobs/{job_id}/requirements` | Roles: super_admin/hr_admin/recruiter | job_id, RequirementsIn | JobOut | – | `jobs_service.replace_requirements` |
| jobs | `PUT /api/v1/jobs/{job_id}/team` | Roles: super_admin/hr_admin/recruiter | job_id, TeamIn | JobOut | – | `jobs_service.replace_team` |
| jobs | `POST /api/v1/jobs/{job_id}/rescore` | Roles: super_admin/hr_admin/recruiter | job_id | RescoreOut | – | `analysis_service.enqueue_job_rescore` |
| offers | `POST /api/v1/offers` | Roles: super_admin/hr_admin/recruiter | OfferCreate | – | – | `offers_service.create_offer` |
| offers | `POST /api/v1/offers/{offer_id}/submit` | Roles: super_admin/hr_admin/recruiter | offer_id | – | – | `offers_service.submit_for_approval` |
| offers | `POST /api/v1/offers/{offer_id}/approve` | Roles: super_admin/hr_admin/hiring_manager | offer_id | – | – | `offers_service.approve_offer` |
| offers | `POST /api/v1/offers/{offer_id}/send` | Roles: super_admin/hr_admin/recruiter | offer_id | – | – | `offers_service.send_offer` |
| offers | `POST /api/v1/offers/{offer_id}/accept` | Roles: super_admin/hr_admin/recruiter | offer_id | – | – | `offers_service.accept_offer` |
| org | `GET /api/v1/config` | Public | – | PublicConfigOut | – | `org_service.public_config` |
| org | `GET /api/v1/org/settings` | Admin (super_admin/hr_admin) | – | OrgSettingsOut | – | `org_service.get_org_settings` |
| org | `PATCH /api/v1/org/settings` | Admin (super_admin/hr_admin) | OrgSettingsPatch | OrgSettingsOut | – | `org_service.update_org_settings` |
| org | `PUT /api/v1/org/logo` | Admin (super_admin/hr_admin) | file:file | OrgSettingsOut | – | `org_service.set_logo` |
| org | `DELETE /api/v1/org/logo` | Admin (super_admin/hr_admin) | – | OrgSettingsOut | – | `org_service.remove_logo` |
| org | `GET /api/v1/departments` | Any active user | IncludeInactive | list[DepartmentOut] | – | `org_service.list_departments` |
| org | `POST /api/v1/departments` | Admin (super_admin/hr_admin) | DepartmentCreate | DepartmentOut | status.HTTP_201_CREATED | `org_service.create_department` |
| org | `PATCH /api/v1/departments/{department_id}` | Admin (super_admin/hr_admin) | department_id, DepartmentPatch | DepartmentOut | – | `org_service.update_department` |
| org | `GET /api/v1/locations` | Any active user | IncludeInactive | list[LocationOut] | – | `org_service.list_locations` |
| org | `POST /api/v1/locations` | Admin (super_admin/hr_admin) | LocationCreate | LocationOut | status.HTTP_201_CREATED | `org_service.create_location` |
| org | `PATCH /api/v1/locations/{location_id}` | Admin (super_admin/hr_admin) | location_id, LocationPatch | LocationOut | – | `org_service.update_location` |
| parsed_profiles | `PATCH /api/v1/parsed-profiles/{profile_id}` | Roles: super_admin/hr_admin/recruiter | profile_id, ParsedProfilePatch | ParsedProfileOut | – | `analysis_service.patch_parsed_profile` |
| public_jobs | `GET /api/v1/public/jobs` | Public | page params, q:q, department_id, location_id | Page[PublicJobListItem] | – | `public_jobs_service.list_public_jobs` |
| public_jobs | `GET /api/v1/public/jobs/filters` | Public | – | PublicJobFilters | – | `public_jobs_service.get_public_filters` |
| public_jobs | `GET /api/v1/public/jobs/{slug}` | Public | slug | PublicJobOut | – | `public_jobs_service.get_public_job` |
| public_jobs | `POST /api/v1/public/jobs/{slug}/apply` | Public | slug, form, file:cv | ApplyResult | status.HTTP_201_CREATED | `applications_service.apply` |
| ratings | `GET /api/v1/applications/{application_id}/ratings` | Any active user | application_id | list[InterviewRatingOut] | – | `ratings_service.list_ratings` |
| ratings | `POST /api/v1/applications/{application_id}/ratings` | Roles: super_admin/hr_admin/recruiter | application_id, InterviewRatingIn | InterviewRatingOut | status.HTTP_201_CREATED | `ratings_service.create_rating` |
| ratings | `GET /api/v1/applications/{application_id}/final-score` | Any active user | application_id | FinalScoreOut | – | `ratings_service.final_score_panel` |
| ratings | `PATCH /api/v1/ratings/{rating_id}` | Roles: super_admin/hr_admin/recruiter | rating_id, InterviewRatingIn | InterviewRatingOut | – | `ratings_service.update_rating` |
| ratings | `DELETE /api/v1/ratings/{rating_id}` | Roles: super_admin/hr_admin/recruiter | rating_id | – | status.HTTP_204_NO_CONTENT | `ratings_service.delete_rating` |
| ratings | `GET /api/v1/org/scoring-weights` | Any active user | – | ScoringWeights | – | `ratings_service.get_scoring_weights` |
| ratings | `PUT /api/v1/org/scoring-weights` | Admin (super_admin/hr_admin) | ScoringWeights | ScoringWeights | – | `ratings_service.set_scoring_weights` |
| requisitions | `GET /api/v1/requisitions` | Any active user | – | – | – | `requisitions_service.list_requisitions` |
| requisitions | `POST /api/v1/requisitions` | Roles: super_admin/hr_admin/recruiter/hiring_manager | RequisitionCreate | – | – | `requisitions_service.create_requisition` |
| requisitions | `POST /api/v1/requisitions/{req_id}/submit` | Roles: super_admin/hr_admin/recruiter/hiring_manager | req_id | – | – | `requisitions_service.submit_requisition` |
| requisitions | `POST /api/v1/requisitions/{req_id}/approve` | Roles: super_admin/hr_admin/recruiter/hiring_manager | req_id | – | – | `requisitions_service.approve_requisition` |
| requisitions | `POST /api/v1/requisitions/{req_id}/convert-to-job` | Roles: super_admin/hr_admin/recruiter/hiring_manager | req_id | – | – | `requisitions_service.convert_to_job` |
| saved_filters | `GET /api/v1/saved-filters` | Any active user | – | list[SavedFilterOut] | – | `saved_filters_service.list_saved` |
| saved_filters | `POST /api/v1/saved-filters` | Any active user | SavedFilterIn | SavedFilterOut | status.HTTP_201_CREATED | `saved_filters_service.create_saved` |
| saved_filters | `PUT /api/v1/saved-filters/{filter_id}` | Any active user | filter_id, SavedFilterIn | SavedFilterOut | – | `saved_filters_service.update_saved` |
| saved_filters | `DELETE /api/v1/saved-filters/{filter_id}` | Any active user | filter_id | – | status.HTTP_204_NO_CONTENT | `saved_filters_service.delete_saved` |
| users | `GET /api/v1/users` | Admin (super_admin/hr_admin) | q:page, q:page_size | UserList | – | `users_service.list_users` |
| users | `GET /api/v1/users/lookup` | Any active user | – | list[UserRef] | – | `actions_service.lookup_users` |
| users | `POST /api/v1/users` | Admin (super_admin/hr_admin) | UserCreate | UserWithTemporaryPassword | status.HTTP_201_CREATED | `users_service.create_user` |
| users | `PATCH /api/v1/users/{user_id}` | Admin (super_admin/hr_admin) | user_id, UserPatch | UserOut | – | `users_service.update_user` |
| users | `POST /api/v1/users/{user_id}/reset-password` | Admin (super_admin/hr_admin) | user_id | UserWithTemporaryPassword | – | `users_service.reset_user_password` |
| users | `PATCH /api/v1/users/{user_id}/role` | Admin (super_admin/hr_admin) | user_id, UserRoleUpdate | UserOut | – | `users_service.change_role` |

### 8.3 Notes on selected endpoints

| Endpoint | Behaviour verified in source |
|---|---|
| `POST /auth/login` | Locks after 5 failures. Dummy hash on unknown email. Sets the refresh cookie and returns the access token. Writes an audit entry. |
| `POST /auth/refresh` | Verifies the cookie JWT and its password fingerprint, checks the Redis revocation list, **rotates** (revokes the old `jti`), and issues new tokens. |
| `POST /auth/logout` | Revokes the refresh `jti` and clears the cookie. **The access token is not revoked** (15 min TTL). |
| `POST /public/jobs/{slug}/apply` | Unauthenticated. 5/h per IP (uses `request.client.host`, not `client_ip()`). Validates the CV, upserts the candidate by `(org, email)`, creates the application, stores the CV, enqueues `process_document`, queues a confirmation email, and records consent. |
| `POST /candidates` | Multipart form with 28 fields plus an optional CV. Creates the candidate, application, document and `ParsedProfile` (PENDING), then enqueues Celery processing. |
| `POST /candidates/quick-parse` | Admin only. Runs `parse_quick_fill` in `asyncio.to_thread`. |
| `POST /candidates/parse-cv`, `POST /candidates/drafts/{id}/files` | Run `parse_cv_preview` **inline on the event loop** (see §16). |
| `GET /documents/{id}/download-url` | Default (`CV_DOWNLOAD_VIA_API=true`): an API URL with a 300 s JWT. Otherwise a presigned S3 URL. |
| `GET /documents/{id}/content` | Streams inline. Reads the whole object into memory. Accepts a Bearer token **or** `?token=`. |
| `POST /applications/bulk-action` | ≤100 ids. `move_stage` and `reject` go through the scoped path. **`tag` and `shortlist` do not run `can_access_job`** (see S-09). |
| `PATCH /applications/{id}/stage` | Requires a rejection reason for REJECTED stages. Writes `ActivityLog` and sends a stage email if a template is bound. Does **not** decrement `jobs.openings` when moving to HIRED. Only `offers.accept` does that. |
| `GET /search` | Global search across jobs and candidates. **Candidates are filtered by `org_id` only** (S-04). |
| `POST /candidates/{id}/anonymize`, `DELETE /candidates/{id}`, `POST /candidates/bulk-delete` | Admin only. Anonymize is partial (S-05). Delete is a hard delete with task revocation and a tombstone. |
| `GET /exports/excel`, `POST /exports/pdf-summaries` | Admin only. Excel limit 5,000 rows. Both write an audit entry. |
| `GET /health` | Public. Checks DB and Redis only (not MinIO or Celery). Returns the version. |

### 8.4 Frontend ↔ backend alignment

**Frontend calls without a backend route: none** (90 calls checked).

**Backend routes with no frontend consumer (verified by searching `apps/web` for the paths):**

| Endpoint | Reason |
|---|---|
| `GET /audit-logs` | Audit UI not built (flag `ENABLE_AUDIT_UI` has no consumer beyond the flag exposure) |
| `GET /candidates/{id}/export` | No UI button |
| `POST /interviews`, `GET /interviews/mine`, `POST /interviews/{id}/scorecard` | Interviews module has no UI |
| `GET/POST /requisitions…` (5 routes) | No UI |
| `POST /offers…` (5 routes) | No UI |
| `POST /email-templates` | No template editor in the UI (only `GET`) |
| `PUT /jobs/{id}/team` | No team editor |
| `POST /jobs/{id}/rescore` | No UI trigger |
| `PATCH /users/{id}/role` | The UI changes roles through `PATCH /users/{id}` |
| `GET /documents/{id}/content` | Used **indirectly** through the URL returned by `download-url` |

**Client methods defined but unused by pages:** `auth.me`, `candidates.emails` (`GET /candidates/{id}/emails`), `candidates.parseCv`, and the `publicJobs.*` client methods (SSR uses `lib/server-api.ts` instead).

**Note:** there is **no** `GET /candidates` (list) or `GET /candidates/{id}` route. The UI builds the candidate list and detail from `/applications` and `/applications/{id}`. A candidate with no application is therefore invisible in the UI. Whether that can occur was not verified.

---

## 9. Database Documentation

**Engine:** PostgreSQL 16. **ORM:** SQLAlchemy 2 (async). **Migrations:** 12 Alembic revisions (`0001`–`0012`), single head `20261125_0012`. No migration was executed during this audit. **32 tables** (verified by `Base.metadata` introspection).

### 9.1 Entity-relationship diagram

```mermaid
erDiagram
    organizations ||--o{ users : has
    organizations ||--o{ departments : has
    organizations ||--o{ locations : has
    organizations ||--o{ pipeline_stages : defines
    organizations ||--o{ jobs : owns
    organizations ||--o{ candidates : owns
    organizations ||--o{ email_templates : has
    organizations ||--o{ saved_filters : has
    organizations ||--o{ requisitions : has
    organizations ||--o{ candidate_drafts : has
    departments ||--o{ jobs : groups
    locations ||--o{ jobs : places
    users ||--o{ job_team : joins
    jobs ||--o{ job_team : has
    jobs ||--o{ job_requirements : has
    jobs ||--o{ applications : receives
    candidates ||--o{ applications : submits
    pipeline_stages ||--o{ applications : holds
    applications ||--o{ match_results : scored_by
    applications ||--o{ notes : has
    applications ||--o{ interview_ratings : rated_by
    applications ||--o{ interviews : schedules
    applications ||--o{ offers : receives
    applications ||--o{ email_logs : logs
    candidates ||--o{ documents : owns
    candidates ||--o{ parsed_profiles : has
    candidates ||--o{ consent_records : records
    candidates ||--o{ notes : has
    candidates ||--o{ activity_logs : logs
    documents ||--o{ parsed_profiles : parsed_into
    documents ||--o{ ats_checks : checked_by
    interviews ||--o{ interview_panel : has
    interviews ||--o{ scorecards : has
    users ||--o{ notifications : receives
    users ||--o{ audit_logs : acts_in
    candidate_drafts ||--o{ candidate_draft_files : stages
```

`orphan_storage_objects` and `scorecard_templates` have no FKs except `org_id` (the latter). `requisitions` is **not** linked to `jobs` by an FK (see §9.4).

### 9.2 Per-table documentation (generated from the SQLAlchemy models)

Notes for reading the tables:
- Every model has `id` (UUID PK, generated in Python by `uuid4`), `created_at` and `updated_at` (server default `now()`).
- Enums are stored as **VARCHAR**, not native PG enums. The length reflects the longest member (e.g. `VARCHAR(9)` for `applications.status`).
- "Indexes" lists those declared **on the model**. Some indexes exist only in migrations (listed in §9.3).
- `Default` shows `srv:` for server defaults, `py:` for Python-side defaults.

**Purpose of each table**

| Table | Purpose | Written by |
|---|---|---|
| `organizations` | The tenant record. `settings` JSONB holds the logo (base64 data URL), scoring weights and branding. | `reference_data`, org service |
| `users` | Staff accounts: role, password hash, lockout counters, `must_change_password`, unused `mfa_secret`. | users service, `init_admin` |
| `departments`, `locations` | Reference data with an `is_active` flag. | org service |
| `pipeline_stages` | Per-org stages, typed (`applied`, …, `rejected`, `hired`). | reference data |
| `jobs`, `job_requirements`, `job_team` | Job posting, structured requirements and weights, and the team used for record-level access. | jobs service |
| `candidates` | Person record: contact, CTC fields, tags, consent flags. Soft-delete through `deleted_at`. | applications, candidate services |
| `applications` | A candidate's application to a job: stage, status, shortlist, reference number. Unique `(candidate_id, job_id)`. | applications service |
| `documents` | Stored files (CV, offer PDF, other): `storage_key`, checksum, virus-scan status. | documents service |
| `parsed_profiles` | The CV parse result (`data` JSONB, `raw_text`, `confidence`, status). | worker |
| `ats_checks` | ATS-readiness result per document. | worker |
| `match_results` | One row per scoring run, with the explanation JSON and `inputs_hash`. | worker, rescore |
| `notes` | Recruiter notes with mentions. | candidate_actions |
| `activity_logs` | Candidate and application timeline events. | many services |
| `audit_logs` | Security-relevant events (login, user changes, exports, delete, anonymize). | `write_audit` |
| `consent_records` | Consent timestamps and text for a candidate. | public apply, manual create |
| `notifications` | In-app notifications (mentions, assignments). | notifications service |
| `email_templates`, `email_logs` | Templates, optionally bound to a trigger stage, and the send history. | emails service |
| `saved_filters` | Per-user saved candidate filters. | saved_filters service |
| `interviews`, `interview_panel`, `scorecards`, `scorecard_templates` | Optional interviews module. | interviews service |
| `interview_ratings` | The 1–5 rating model used by the UI (not the same as `scorecards`). | ratings service |
| `requisitions`, `offers` | Optional hiring modules. | requisitions / offers services |
| `candidate_drafts`, `candidate_draft_files` | Temporary staging area (24 h) for the Add-Candidate flow. | drafts service |
| `orphan_storage_objects` | Keys queued for deletion when a DB write fails after the upload. | storage_cleanup |

**Column detail**


#### `activity_logs`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `candidate_id` | UUID | Y |  | FK → `candidates.id` ON DELETE CASCADE |
| `application_id` | UUID | Y |  | FK → `applications.id` ON DELETE CASCADE |
| `actor_id` | UUID | Y |  | FK → `users.id` ON DELETE SET NULL |
| `action` | VARCHAR(100) | N |  |  |
| `metadata` | JSONB | N | srv:{} |  |
| `occurred_at` | DATETIME | N | srv:now() |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_activity_logs_occurred_at(occurred_at); ix_activity_logs_application_id(application_id); ix_activity_logs_actor_id(actor_id); ix_activity_logs_candidate_id(candidate_id); ix_activity_logs_action(action)

#### `applications`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `candidate_id` | UUID | N |  | FK → `candidates.id` ON DELETE CASCADE |
| `job_id` | UUID | N |  | FK → `jobs.id` ON DELETE CASCADE |
| `stage_id` | UUID | N |  | FK → `pipeline_stages.id` ON DELETE RESTRICT |
| `status` | VARCHAR(9) | N | srv:active |  |
| `reference_no` | VARCHAR(32) | N |  |  |
| `rejection_reason` | TEXT | Y |  |  |
| `cover_letter` | TEXT | Y |  |  |
| `answers` | JSONB | N | srv:{} |  |
| `applied_at` | DATETIME | N | srv:now() |  |
| `stage_entered_at` | DATETIME | N | srv:now() |  |
| `assigned_recruiter_id` | UUID | Y |  | FK → `users.id` ON DELETE SET NULL |
| `is_shortlisted` | BOOLEAN | N | srv:false |  |
| `overall_rating` | NUMERIC(3, 2) | Y |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (reference_no); (candidate_id, job_id)
- Indexes (model-declared): ix_applications_job_id_stage_id(job_id, stage_id); ix_applications_overall_rating(overall_rating); ix_applications_assigned_recruiter_id(assigned_recruiter_id); ix_applications_applied_at(applied_at); ix_applications_job_id(job_id); ix_applications_status(status); ix_applications_candidate_id(candidate_id); ix_applications_stage_id(stage_id)

#### `ats_checks`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `document_id` | UUID | N |  | FK → `documents.id` ON DELETE CASCADE |
| `score` | INTEGER | N |  |  |
| `checks` | JSONB | N | srv:[] |  |
| `engine_version` | VARCHAR(50) | N |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_ats_checks_document_id(document_id); ix_ats_checks_score(score)

#### `audit_logs`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `actor_id` | UUID | Y |  | FK → `users.id` ON DELETE SET NULL |
| `action` | VARCHAR(100) | N |  |  |
| `entity_type` | VARCHAR(100) | N |  |  |
| `entity_id` | CHAR(32) | Y |  |  |
| `ip` | VARCHAR(64) | Y |  |  |
| `user_agent` | VARCHAR(500) | Y |  |  |
| `diff` | JSONB | N | srv:{} |  |
| `occurred_at` | DATETIME | N | srv:now() |  |
| `id` | UUID | N | py:callable | PK  |

- Indexes (model-declared): ix_audit_logs_entity_id(entity_id); ix_audit_logs_action(action); ix_audit_logs_occurred_at(occurred_at); ix_audit_logs_entity_type(entity_type); ix_audit_logs_actor_id(actor_id)

#### `candidate_draft_files`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `draft_id` | UUID | N |  | FK → `candidate_drafts.id` ON DELETE CASCADE |
| `storage_key` | VARCHAR(500) | N |  |  |
| `file_name` | VARCHAR(255) | N |  |  |
| `mime_type` | VARCHAR(100) | N |  |  |
| `size` | BIGINT | N |  |  |
| `checksum` | VARCHAR(64) | N |  |  |
| `parsed_preview` | JSONB | Y |  |  |
| `created_at` | DATETIME | N | srv:now() |  |
| `id` | UUID | N | py:callable | PK  |

- Indexes (model-declared): ix_candidate_draft_files_draft_id(draft_id)

#### `candidate_drafts`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `created_by` | UUID | N |  | FK → `users.id` ON DELETE CASCADE |
| `expires_at` | DATETIME | N | py:callable |  |
| `created_at` | DATETIME | N | srv:now() |  |
| `id` | UUID | N | py:callable | PK  |

- Indexes (model-declared): ix_candidate_drafts_org_id(org_id); ix_candidate_drafts_created_by(created_by); ix_candidate_drafts_expires_at(expires_at)

#### `candidates`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `first_name` | VARCHAR(100) | N |  |  |
| `last_name` | VARCHAR(100) | N |  |  |
| `email` | VARCHAR(320) | N |  |  |
| `phone` | VARCHAR(40) | Y |  |  |
| `current_location` | VARCHAR(200) | Y |  |  |
| `current_company` | VARCHAR(200) | Y |  |  |
| `current_title` | VARCHAR(200) | Y |  |  |
| `total_experience_years` | NUMERIC(4, 1) | Y |  |  |
| `current_ctc` | NUMERIC(14, 2) | Y |  |  |
| `current_ctc_currency` | VARCHAR(3) | N | srv:INR |  |
| `current_ctc_unit` | VARCHAR(2) | N | srv:pa |  |
| `current_ctc_negotiable` | BOOLEAN | N | srv:false |  |
| `expected_ctc` | NUMERIC(14, 2) | Y |  |  |
| `expected_ctc_currency` | VARCHAR(3) | N | srv:INR |  |
| `expected_ctc_unit` | VARCHAR(2) | N | srv:pa |  |
| `expected_ctc_negotiable` | BOOLEAN | N | srv:false |  |
| `offered_ctc` | NUMERIC(14, 2) | Y |  |  |
| `offered_ctc_currency` | VARCHAR(3) | N | srv:INR |  |
| `offered_ctc_unit` | VARCHAR(2) | N | srv:pa |  |
| `offered_ctc_negotiable` | BOOLEAN | N | srv:false |  |
| `notice_period_days` | INTEGER | Y |  |  |
| `linkedin_url` | VARCHAR(500) | Y |  |  |
| `portfolio_url` | VARCHAR(500) | Y |  |  |
| `department_id` | UUID | Y |  | FK → `departments.id` ON DELETE SET NULL |
| `source` | VARCHAR(11) | N | srv:career_site |  |
| `tags` | ARRAY | N | srv:{} |  |
| `is_talent_pool` | BOOLEAN | N | srv:false |  |
| `anonymized_at` | DATETIME | Y |  |  |
| `consent_given_at` | DATETIME | Y |  |  |
| `consent_version` | VARCHAR(20) | Y |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |
| `deleted_at` | DATETIME | Y |  |  |

- Unique: (org_id, email)
- Indexes (model-declared): ix_candidates_notice_period_days(notice_period_days); ix_candidates_expected_ctc_lookup(expected_ctc_currency, expected_ctc_unit, expected_ctc); ix_candidates_current_title_trgm(current_title); ix_candidates_department_id(department_id); ix_candidates_current_company_trgm(current_company); ix_candidates_first_name_trgm(first_name); ix_candidates_phone(phone); ix_candidates_current_location(current_location); ix_candidates_source(source); ix_candidates_tags(tags); ix_candidates_org_id(org_id); ix_candidates_last_name_trgm(last_name); ix_candidates_total_experience_years(total_experience_years)

#### `consent_records`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `candidate_id` | UUID | N |  | FK → `candidates.id` ON DELETE CASCADE |
| `purpose` | VARCHAR(200) | N |  |  |
| `version` | VARCHAR(40) | N |  |  |
| `granted_at` | DATETIME | N | srv:now() |  |
| `ip` | VARCHAR(64) | Y |  |  |
| `withdrawn_at` | DATETIME | Y |  |  |
| `notes` | TEXT | Y |  |  |
| `id` | UUID | N | py:callable | PK  |

- Indexes (model-declared): ix_consent_records_candidate_id(candidate_id)

#### `departments`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `name` | VARCHAR(200) | N |  |  |
| `head_user_id` | UUID | Y |  | FK → `users.id` ON DELETE SET NULL |
| `is_active` | BOOLEAN | N | srv:true |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (org_id, name)
- Indexes (model-declared): ix_departments_head_user_id(head_user_id); ix_departments_org_id(org_id)

#### `documents`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `candidate_id` | UUID | N |  | FK → `candidates.id` ON DELETE CASCADE |
| `application_id` | UUID | Y |  | FK → `applications.id` ON DELETE SET NULL |
| `type` | VARCHAR(12) | N |  |  |
| `file_name` | VARCHAR(255) | N |  |  |
| `mime_type` | VARCHAR(100) | N |  |  |
| `size` | BIGINT | N |  |  |
| `storage_key` | VARCHAR(500) | N |  |  |
| `checksum` | VARCHAR(64) | N |  |  |
| `is_primary` | BOOLEAN | N | srv:false |  |
| `virus_scan_status` | VARCHAR(8) | N | srv:pending |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (storage_key)
- Indexes (model-declared): ix_documents_candidate_id(candidate_id); ix_documents_application_id(application_id)

#### `email_logs`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `candidate_id` | UUID | N |  | FK → `candidates.id` ON DELETE CASCADE |
| `application_id` | UUID | Y |  | FK → `applications.id` ON DELETE SET NULL |
| `template_key` | VARCHAR(100) | Y |  |  |
| `to` | VARCHAR(320) | N |  |  |
| `subject` | VARCHAR(500) | N |  |  |
| `body` | TEXT | N |  |  |
| `status` | VARCHAR(40) | N | srv:sent |  |
| `sent_by` | UUID | Y |  | FK → `users.id` ON DELETE SET NULL |
| `sent_at` | DATETIME | N | srv:now() |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_email_logs_application_id(application_id); ix_email_logs_sent_by(sent_by); ix_email_logs_candidate_id(candidate_id)

#### `email_templates`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `key` | VARCHAR(100) | N |  |  |
| `subject` | VARCHAR(500) | N |  |  |
| `body_html` | TEXT | N |  |  |
| `variables` | ARRAY | N | srv:{} |  |
| `trigger_stage_id` | UUID | Y |  | FK → `pipeline_stages.id` ON DELETE SET NULL |
| `is_active` | BOOLEAN | N | srv:true |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_email_templates_org_id(org_id); ix_email_templates_trigger_stage_id(trigger_stage_id); ix_email_templates_key(key)

#### `interview_panel`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `interview_id` | UUID | N |  | FK → `interviews.id` ON DELETE CASCADE |
| `user_id` | UUID | N |  | FK → `users.id` ON DELETE CASCADE |
| `feedback_submitted_at` | DATETIME | Y |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (interview_id, user_id)
- Indexes (model-declared): ix_interview_panel_interview_id(interview_id); ix_interview_panel_user_id(user_id)

#### `interview_ratings`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `application_id` | UUID | N |  | FK → `applications.id` ON DELETE CASCADE |
| `round_name` | VARCHAR(200) | N |  |  |
| `interviewed_at` | DATETIME | N |  |  |
| `interviewer_name` | VARCHAR(200) | N |  |  |
| `interviewer_id` | UUID | Y |  | FK → `users.id` ON DELETE SET NULL |
| `mode` | VARCHAR(40) | N | srv:video |  |
| `comments` | TEXT | Y |  |  |
| `skill_ratings` | JSONB | N | srv:[] |  |
| `overall_rating` | INTEGER | N |  |  |
| `recommendation` | VARCHAR(10) | N |  |  |
| `strengths` | TEXT | Y |  |  |
| `concerns` | TEXT | Y |  |  |
| `created_by` | UUID | Y |  | FK → `users.id` ON DELETE SET NULL |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_interview_ratings_interviewed_at(interviewed_at); ix_interview_ratings_application_id(application_id); ix_interview_ratings_interviewer_id(interviewer_id); ix_interview_ratings_org_id(org_id); ix_interview_ratings_created_by(created_by)

#### `interviews`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `application_id` | UUID | N |  | FK → `applications.id` ON DELETE CASCADE |
| `round_name` | VARCHAR(200) | N |  |  |
| `type` | VARCHAR(10) | N |  |  |
| `mode` | VARCHAR(6) | N |  |  |
| `scheduled_at` | DATETIME | N |  |  |
| `duration_min` | INTEGER | N | srv:60 |  |
| `meeting_link` | VARCHAR(500) | Y |  |  |
| `location` | VARCHAR(300) | Y |  |  |
| `status` | VARCHAR(11) | N | srv:scheduled |  |
| `created_by` | UUID | N |  | FK → `users.id` ON DELETE SET NULL |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_interviews_status(status); ix_interviews_created_by(created_by); ix_interviews_scheduled_at(scheduled_at); ix_interviews_application_id(application_id)

#### `job_requirements`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `job_id` | UUID | N |  | FK → `jobs.id` ON DELETE CASCADE |
| `required_skills` | JSONB | N | srv:[] |  |
| `preferred_skills` | JSONB | N | srv:[] |  |
| `min_experience` | NUMERIC(4, 1) | Y |  |  |
| `max_experience` | NUMERIC(4, 1) | Y |  |  |
| `education_level` | VARCHAR(100) | Y |  |  |
| `certifications` | JSONB | N | srv:[] |  |
| `weights_override` | JSONB | Y |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_job_requirements_job_id(job_id) UNIQUE

#### `job_team`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `job_id` | UUID | N |  | FK → `jobs.id` ON DELETE CASCADE |
| `user_id` | UUID | N |  | FK → `users.id` ON DELETE CASCADE |
| `team_role` | VARCHAR(11) | N |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (job_id, user_id, team_role)
- Indexes (model-declared): ix_job_team_job_id(job_id); ix_job_team_user_id(user_id)

#### `jobs`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `requisition_id` | UUID | Y |  |  |
| `title` | VARCHAR(200) | N |  |  |
| `slug` | VARCHAR(220) | N |  |  |
| `department_id` | UUID | Y |  | FK → `departments.id` ON DELETE SET NULL |
| `location_id` | UUID | Y |  | FK → `locations.id` ON DELETE SET NULL |
| `work_mode` | VARCHAR(6) | N |  |  |
| `employment_type` | VARCHAR(10) | N |  |  |
| `level` | VARCHAR(50) | Y |  |  |
| `description` | TEXT | N | srv: |  |
| `responsibilities` | TEXT | Y |  |  |
| `qualifications` | TEXT | Y |  |  |
| `salary_min` | NUMERIC(12, 2) | Y |  |  |
| `salary_max` | NUMERIC(12, 2) | Y |  |  |
| `salary_currency` | VARCHAR(3) | Y |  |  |
| `openings` | INTEGER | N | srv:1 |  |
| `status` | VARCHAR(7) | N | srv:draft |  |
| `closes_at` | DATETIME | Y |  |  |
| `hiring_manager_id` | UUID | Y |  | FK → `users.id` ON DELETE SET NULL |
| `created_by` | UUID | Y |  | FK → `users.id` ON DELETE SET NULL |
| `published_at` | DATETIME | Y |  |  |
| `screening_questions` | JSONB | N | srv:[] |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |
| `deleted_at` | DATETIME | Y |  |  |

- Unique: (slug)
- Indexes (model-declared): ix_jobs_hiring_manager_id(hiring_manager_id); ix_jobs_org_id(org_id); ix_jobs_department_id(department_id); ix_jobs_location_id(location_id); ix_jobs_status(status); ix_jobs_created_by(created_by); ix_jobs_requisition_id(requisition_id)

#### `locations`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `name` | VARCHAR(200) | N |  |  |
| `city` | VARCHAR(120) | Y |  |  |
| `country` | VARCHAR(120) | Y |  |  |
| `is_active` | BOOLEAN | N | srv:true |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (org_id, name)
- Indexes (model-declared): ix_locations_org_id(org_id)

#### `match_results`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `application_id` | UUID | N |  | FK → `applications.id` ON DELETE CASCADE |
| `overall_score` | INTEGER | N |  |  |
| `breakdown` | JSONB | N | srv:{} |  |
| `matched_skills` | ARRAY | N | srv:{} |  |
| `missing_required` | ARRAY | N | srv:{} |  |
| `missing_preferred` | ARRAY | N | srv:{} |  |
| `extra_skills` | ARRAY | N | srv:{} |  |
| `explanation` | JSONB | N | srv:{} |  |
| `engine_version` | VARCHAR(50) | N |  |  |
| `inputs_hash` | VARCHAR(64) | N |  |  |
| `computed_at` | DATETIME | N | srv:now() |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_match_results_overall_score(overall_score); ix_match_results_application_id(application_id)

#### `notes`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `candidate_id` | UUID | N |  | FK → `candidates.id` ON DELETE CASCADE |
| `application_id` | UUID | Y |  | FK → `applications.id` ON DELETE SET NULL |
| `author_id` | UUID | N |  | FK → `users.id` ON DELETE CASCADE |
| `body` | TEXT | N |  |  |
| `mentions` | ARRAY | N | srv:{} |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_notes_candidate_id(candidate_id); ix_notes_application_id(application_id); ix_notes_body_trgm(body); ix_notes_author_id(author_id)

#### `notifications`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `user_id` | UUID | N |  | FK → `users.id` ON DELETE CASCADE |
| `type` | VARCHAR(100) | N |  |  |
| `payload` | JSONB | N | srv:{} |  |
| `read_at` | DATETIME | Y |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_notifications_user_id(user_id); ix_notifications_type(type)

#### `offers`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `application_id` | UUID | N |  | FK → `applications.id` ON DELETE CASCADE |
| `designation` | VARCHAR(200) | N |  |  |
| `ctc_breakdown` | JSONB | N | srv:{} |  |
| `joining_date` | DATE | Y |  |  |
| `expires_at` | DATETIME | Y |  |  |
| `status` | VARCHAR(16) | N | srv:draft |  |
| `approval_chain` | JSONB | N | srv:[] |  |
| `document_id` | UUID | Y |  | FK → `documents.id` ON DELETE SET NULL |
| `sent_at` | DATETIME | Y |  |  |
| `responded_at` | DATETIME | Y |  |  |
| `created_by` | UUID | N |  | FK → `users.id` ON DELETE SET NULL |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_offers_status(status); ix_offers_created_by(created_by); ix_offers_application_id(application_id)

#### `organizations`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `name` | VARCHAR(200) | N |  |  |
| `domain` | VARCHAR(255) | Y |  |  |
| `settings` | JSONB | N | srv:{} |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): none beyond PK/unique

#### `orphan_storage_objects`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `storage_key` | VARCHAR(500) | N |  |  |
| `reason` | VARCHAR(100) | N | srv:candidate_deleted |  |
| `attempts` | INTEGER | N | srv:0 |  |
| `last_error` | VARCHAR(200) | Y |  |  |
| `last_attempt_at` | DATETIME | Y |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (storage_key)
- Indexes (model-declared): none beyond PK/unique

#### `parsed_profiles`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `document_id` | UUID | N |  | FK → `documents.id` ON DELETE CASCADE |
| `candidate_id` | UUID | N |  | FK → `candidates.id` ON DELETE CASCADE |
| `parse_status` | VARCHAR(10) | N | srv:pending |  |
| `parser_version` | VARCHAR(50) | Y |  |  |
| `raw_text` | TEXT | Y |  |  |
| `data` | JSONB | N | srv:{} |  |
| `total_experience_years` | NUMERIC(4, 1) | Y |  |  |
| `confidence` | JSONB | N | srv:{} |  |
| `corrected_data` | JSONB | Y |  |  |
| `error` | TEXT | Y |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_parsed_profiles_raw_text_trgm(raw_text); ix_parsed_profiles_data(data); ix_parsed_profiles_document_id(document_id); ix_parsed_profiles_candidate_id(candidate_id); ix_parsed_profiles_parse_status(parse_status)

#### `pipeline_stages`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `name` | VARCHAR(100) | N |  |  |
| `order` | INTEGER | N |  |  |
| `type` | VARCHAR(9) | N |  |  |
| `is_default` | BOOLEAN | N | srv:false |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (org_id, name); (org_id, order)
- Indexes (model-declared): ix_pipeline_stages_org_id(org_id)

#### `requisitions`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `title` | VARCHAR(200) | N |  |  |
| `department_id` | UUID | Y |  | FK → `departments.id` ON DELETE SET NULL |
| `requested_by` | UUID | N |  | FK → `users.id` ON DELETE CASCADE |
| `headcount` | INTEGER | N | srv:1 |  |
| `budget_min` | NUMERIC(14, 2) | Y |  |  |
| `budget_max` | NUMERIC(14, 2) | Y |  |  |
| `justification` | TEXT | Y |  |  |
| `status` | VARCHAR(8) | N | srv:draft |  |
| `approved_by` | UUID | Y |  | FK → `users.id` ON DELETE SET NULL |
| `approved_at` | DATETIME | Y |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_requisitions_approved_by(approved_by); ix_requisitions_status(status); ix_requisitions_department_id(department_id); ix_requisitions_requested_by(requested_by); ix_requisitions_org_id(org_id)

#### `saved_filters`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `user_id` | UUID | N |  | FK → `users.id` ON DELETE CASCADE |
| `name` | VARCHAR(100) | N |  |  |
| `filters` | JSONB | N | srv:{} |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (user_id, name)
- Indexes (model-declared): ix_saved_filters_user_id(user_id); ix_saved_filters_org_id(org_id)

#### `scorecard_templates`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `name` | VARCHAR(200) | N |  |  |
| `competencies` | JSONB | N | srv:[] |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Indexes (model-declared): ix_scorecard_templates_org_id(org_id)

#### `scorecards`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `interview_id` | UUID | N |  | FK → `interviews.id` ON DELETE CASCADE |
| `interviewer_id` | UUID | N |  | FK → `users.id` ON DELETE CASCADE |
| `ratings` | JSONB | N | srv:{} |  |
| `comments` | TEXT | Y |  |  |
| `recommendation` | VARCHAR(10) | Y |  |  |
| `submitted_at` | DATETIME | Y |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (interview_id, interviewer_id)
- Indexes (model-declared): ix_scorecards_interview_id(interview_id); ix_scorecards_interviewer_id(interviewer_id)

#### `users`

| Column | Type | Null | Default | Key / FK |
|---|---|---|---|---|
| `org_id` | UUID | N |  | FK → `organizations.id` ON DELETE CASCADE |
| `email` | VARCHAR(320) | N |  |  |
| `password_hash` | VARCHAR(255) | N |  |  |
| `full_name` | VARCHAR(200) | N |  |  |
| `role` | VARCHAR(14) | N |  |  |
| `is_active` | BOOLEAN | N | srv:true |  |
| `must_change_password` | BOOLEAN | N | srv:false |  |
| `last_login_at` | DATETIME | Y |  |  |
| `mfa_secret` | VARCHAR(255) | Y |  |  |
| `failed_login_attempts` | INTEGER | N | srv:0 |  |
| `locked_until` | DATETIME | Y |  |  |
| `id` | UUID | N | py:callable | PK  |
| `created_at` | DATETIME | N | srv:now() |  |
| `updated_at` | DATETIME | N | srv:now() |  |

- Unique: (email)
- Indexes (model-declared): ix_users_role(role); ix_users_org_id(org_id)

### 9.3 Indexes created only in migrations (verified in migration source)

- `candidates`: GIN trigram on `first_name`, `last_name`, `current_company`, `current_title`, plus GIN on `tags`.
- `notes.body` and `parsed_profiles.raw_text`: GIN trigram (migration `…0009_search_and_filter_indexes`).
- `parsed_profiles.data`: GIN (migration 0002).
- Extensions: `vector`, `pg_trgm` (migration 0001).

These are not declared on the models. `alembic revision --autogenerate` would therefore try to drop them. Whether the repository's drift check catches this was not verified, because CI only runs upgrade, downgrade and upgrade.

### 9.4 Data-integrity observations

| # | Observation | Severity | Confidence |
|---|---|---|---|
| D-1 | `offers.created_by` and `interviews.created_by` are `NOT NULL`, but the FK uses `ON DELETE SET NULL`. Deleting such a user would fail. | Low | Verified (model) |
| D-2 | `jobs.requisition_id` has no foreign key. | Low | Verified |
| D-3 | `applications` has no `org_id`. Tenant isolation depends on joining through `jobs` everywhere. | Medium (design) | Verified |
| D-4 | `applications.job_id` has a single-column index plus the composite `(job_id, stage_id)`. The single index is redundant. | Info | Verified |
| D-5 | `users.email` is globally unique, while `candidates` are unique per `(org_id, email)`. | Info | Verified |
| D-6 | `users.mfa_secret` is unused. | Info | Verified |
| D-7 | The `vector` extension is installed but unused. The data-model doc mentions future embedding columns. | Info | Verified |
| D-8 | `analytics.overview` counts interviews and offers without an org filter and catches a bare `Exception`, which could hide an aborted transaction. | Low | Verified |
| D-9 | Soft delete (`deleted_at`) exists on jobs and candidates. Hard delete exists in `candidate_delete.py`. Retention sets `deleted_at` but leaves the related rows. | Medium | Verified |
| D-10 | Models and migrations were not compared against a live database. Drift is **unable to verify** (no Postgres available). | – | Unable to verify |

### 9.5 Migration history

`0001` extensions → `0002` auth and core model → `0003` reference-number sequence → `20261121_0004` phase 3–7 tables → `0005` `must_change_password` and active flags → `0006` align tables with models → `0007` salary fields → `0008` interview ratings → `0009` saved filters → `0010` search indexes → `0011` orphan storage → `0012` candidate drafts. The "align phase 3–7 tables with models" revision (`0006`) indicates a past model/migration drift that was fixed after the fact.

---

## 10. AI and Matching Architecture

### 10.1 Summary (verified)

There is **no machine-learning model, LLM, embedding, vector search or external AI service** anywhere in the codebase. "AI" in this product means **deterministic, rule-based text processing**, which runs locally.

| Component | Version tag | What it does |
|---|---|---|
| Text extraction (`extract.py`) | – | pdfplumber → pypdf fallback → OCR (pypdfium2 render + Tesseract) when extracted text is under 200 characters. DOCX through python-docx. |
| Parser (`parser.py`) | `rule-1.3` | Regex for email, phone and links. Section segmentation. A 564-entry skills taxonomy (`data/skills.json`) with synonyms. Experience and education block parsers. spaCy `en_core_web_sm` NER as a fallback for name, organisations and location. Per-field confidence. Autofill only above `AUTOFILL_MIN_CONFIDENCE = 0.6`. |
| ATS check (`ats_check.py`) | `ats-1.0` | 12 formatting and content checks (A1–A12) that produce a score and issue list. |
| Matcher (`matcher.py`) | `match-1.0` | Weighted score against `job_requirements`. |
| Explanation (`explain.py`) | – | JSON with per-component scores, matched and missing skills, hard flags and a disclaimer. |
| Quick Fill (`quick_fill/`) | – | Pasted-text field extractor (admin only). |

### 10.2 Match scoring

Default weights (percent): `required_skills 40`, `preferred_skills 10`, `experience 20`, `title 10`, `education 10`, `location 10`. A job can override the weights through `job_requirements`. Weights are **renormalized over the components that are active** (e.g. a job with no preferred skills).

- **Skills:** canonical-name set match.
- **Title:** TF-IDF cosine similarity (scikit-learn `TfidfVectorizer`) with a Jaccard fallback. This is the only place scikit-learn is used.
- **Location:** substring match plus a notice-period rule.
- **Hard flags** (e.g. mandatory certificate missing) are shown but **do not reduce or block** the score.
- `inputs_hash` (sha256) records the inputs, so repeated scoring runs are comparable.
- The explanation JSON carries: "Score is advisory; a recruiter makes the decision."

**Final composite** (`ratings.final_score_panel`): `match_weight` and `interview_weight` (default 50/50, must sum to 100) combine the match score with the average interview rating × 20. The ATS score is displayed but **not** part of the composite. The response model repeats the advisory note.

### 10.3 Compliance with the project rules

| Rule | Finding |
|---|---|
| "AI/match scores are advisory; never auto-reject or auto-advance" | **Complies.** No code path moves a stage or rejects based on a score (checked `cv_processing`, `analysis`, `applications`). |
| "Never use name, gender, age, photo, or nationality as a scoring feature" | **Complies.** None of these feature in the matcher. `location` is the only demographic-adjacent input, and it is a job-relevant, documented component. |
| "The CV engine must stay a pure Python package" | **Complies.** No `fastapi` import under `cv_engine/`. |
| "Handle PII carefully" | Mostly compliant (see §15). |

### 10.4 Limitations

- **No semantic matching.** Requirement `CV-09` (embeddings) is a "Should" item and is not implemented. The `data-model.md` text about vector columns describes a future phase.
- Skills are matched by dictionary. Skills outside the taxonomy are invisible. Synonym coverage is finite.
- `spaCy` NER quality depends on the `en_core_web_sm` model. In the local `.venv` the model is **not installed** (the parser logs `spacy_model_missing_en_core_web_sm` and degrades silently). Docker installs it. Local test runs therefore exercise the no-NER path.
- Real-world accuracy was not measured in this audit. Developer scripts (`eval_real_cvs.py`, `quick_fill_accuracy.py`) exist but were not run, because they need real CVs and a DB.
- A test run of the pure engine tests passed (695 tests, 2.85 s).

---

## 11. File Storage Architecture

### 11.1 Layout

| Item | Detail (verified) |
|---|---|
| Backend | S3-compatible through boto3. MinIO in Docker. Bucket `cvs` (created by the `minio-init` container). |
| Permanent key | `{org_id}/{candidate_id}/{document_id}.{ext}` |
| Draft key | `drafts/{org_id}/{draft_id}/{file_id}.{ext}` |
| Offer PDFs | Same layout as the permanent key, with the extension `.pdf`. |
| Org logo | **Not in object storage.** Stored as a base64 data URL inside `organizations.settings` JSONB (≤256 KB). |
| Public access | None. In production the MinIO API and console are not published. |

### 11.2 Upload path

1. `validate_cv`: magic bytes (`%PDF-` or a ZIP containing `word/document.xml`), 5 MB maximum, and optional ClamAV INSTREAM scan. The scan is skipped if `CLAMAV_HOST` is unset (the local `.env` leaves it empty). `INFECTED` is rejected.
2. A `Document` row and a `ParsedProfile` (PENDING) are created. The object is written to storage and the DB is committed. Then the Celery task is enqueued.
3. If the DB commit fails after a successful upload, an `orphan_storage_objects` row (or the hourly cleanup) removes the object.

### 11.3 Download path

- `GET /documents/{id}/download-url` returns an **API URL** carrying a 300 s `download` JWT (default). With `CV_DOWNLOAD_VIA_API=false` it returns a presigned S3 URL, which needs a browser-reachable `S3_PUBLIC_ENDPOINT_URL`.
- `GET /documents/{id}/content` streams the file with an inline disposition. It **loads the entire object into memory** and applies record-level access checks.
- Tokens are **not single-use** inside the 300 s window.

### 11.4 Lifecycle

| Event | Storage effect |
|---|---|
| Draft cancelled or expired (24 h) | Draft files deleted (`draft_cleanup`, hourly) |
| Candidate hard-deleted | All candidate objects deleted. A Redis tombstone stops late workers from re-creating data. |
| Anonymize | **CV objects are not touched** (S-05) |
| Retention job | Deletes objects, keeps the `Document` row and parsed text (S-06) |
| Backup | `scripts/backup.sh` mirrors the bucket with `mc`. Mirror failure is swallowed with `|| true`. |

---

## 12. Background Jobs and Caching

### 12.1 Celery

Config (`workers/celery_app.py`): JSON serializer, `acks_late`, `reject_on_worker_lost`, `worker_prefetch_multiplier=1`, `result_expires=3600`. **One default queue**, with no time limits (`task_time_limit` / `soft_time_limit` are not set).

| Task | Trigger | Retry policy | Purpose |
|---|---|---|---|
| `ping` | health | – | Liveness |
| `send_email` | API (apply confirmation, stage emails, password reset, interviews) | autoretry on `OSError`/`SMTPException`, max 3 | SMTP send |
| `process_document` | upload, reprocess, apply | max 5, exponential backoff to 600 s | Extract → parse → ATS → fill → score → log |
| `rescore_job` | **Only** `POST /jobs/{id}/rescore` (no UI calls it). Editing requirements does **not** enqueue it. | max 3 | Re-score all applications of a job |
| `run_retention_rejected` | Beat, daily 03:15 | – | Only scheduled if `RETENTION_REJECTED_DAYS > 0` (currently 0) |
| `cleanup_orphan_storage` | Beat, hourly at :07 | – | Delete queued orphan keys |
| `cleanup_expired_drafts` | Beat, hourly at :22 | – | Delete expired drafts |

Worker concurrency: 2 in the dev compose and **1 in prod**. Because there is a single queue, **password-reset emails wait behind CV-processing jobs** when the production worker is busy.

```mermaid
flowchart LR
    API["FastAPI request"] -->|"enqueue .delay()"| BROKER[("Valkey db1 broker")]
    BEAT["celery beat"] -->|"hourly / daily schedule"| BROKER
    BROKER --> WORKER["celery worker, concurrency 1 in prod"]
    WORKER -->|"read / write CV"| MINIO[("MinIO bucket cvs")]
    WORKER -->|"sync psycopg3 session"| PG[("PostgreSQL")]
    WORKER -->|"SMTP"| SMTP["SMTP server / Mailpit"]
    WORKER -->|"results db2, TTL 1h"| RES[("Valkey db2")]
    WORKER -->|"check cv:deleted_candidates"| REDIS0[("Valkey db0")]
```

### 12.2 Redis / Valkey usage (verified)

| DB | Keys / purpose |
|---|---|
| db0 (app) | `ratelimit:api:{ip}:{minute}`, `ratelimit:login:{ip}`, `ratelimit:forgot:{ip}`, `ratelimit:apply:{ip}`, `ratelimit:quick-parse:{user}`, `auth:revoked:{jti}`, set `cv:deleted_candidates` (7-day TTL) |
| db1 | Celery broker |
| db2 | Celery results (TTL 3600 s) |

Valkey runs with persistence (`--appendonly yes`). There is **no data caching** layer. Every read hits PostgreSQL. The browser-side TanStack Query cache is the only cache (30 s `staleTime`). Next.js server fetches use `cache: "no-store"`.

Notes:
- The global rate limiter is a **fixed window** and **fails open** when Redis is unavailable (by design, to avoid an outage).
- Celery task arguments (including email bodies, and so password-reset links) are stored in the broker, and are persisted by AOF until consumed (S-20).
- The dev compose publishes Valkey on `6379` with **no password**. The prod compose does not publish it.

---

## 13. Docker and Infrastructure

Docker was **not** accessible from the audit sandbox (`permission denied` on the socket). Nothing in this section was observed at runtime, and `docker compose config` was not run. All of it comes from reading the compose files and Dockerfiles.

### 13.1 Compose files

| File | Project | Purpose |
|---|---|---|
| `docker-compose.yml` | `hr-portal` | Development. Bind-mounts source, `uvicorn --reload`, web `dev` target, publishes many host ports. |
| `docker-compose.prod.yml` | `hr-portal-prod` | Production. Only Caddy publishes ports (80/443). All services `restart: unless-stopped`. |
| `docker-compose.e2e.yml` | e2e | Isolated stack with tmpfs storage and a Playwright runner (`mcr.microsoft.com/playwright:v1.49.1-jammy`). |

### 13.2 Services

| Service | Image / build | Dev ports | Prod ports | Persistence |
|---|---|---|---|---|
| postgres | `pgvector/pgvector:pg16` | 5432 | none | named volume |
| redis | `valkey/valkey:8-alpine` (AOF on) | 6379 | none | named volume |
| minio | `cgr.dev/chainguard/minio:latest` | 9000, 9001 | none (no console) | named volume |
| minio-init | `minio-client:latest` | – | – | – |
| mailpit | `axllent/mailpit:latest` | 1025, 8025 | not present | – |
| api | `apps/api/Dockerfile` | 8001→8000 | none | none |
| worker | same image, `celery worker` | – | – | – |
| beat | same image, `celery beat` | – | – | – |
| web | `apps/web/Dockerfile` (`dev` / `prod` targets) | 3000 | none | – |
| caddy | `caddy:2-alpine` | – | **80, 443** | named volumes (certs) |
| clamav | `clamav/clamav:1.4` | – | optional profile | – |

The prod compose file defines 7 `healthcheck:` blocks. Which services carry them was not tabulated; the dev/prod `api` and `web` health commands were not executed.

### 13.3 Container communication

```mermaid
flowchart TB
    subgraph host["Docker host (prod compose project hr-portal-prod)"]
        subgraph net["default compose network"]
            CADDY["caddy 80/443"]
            WEB["web: Next.js standalone :3000"]
            API["api: uvicorn :8000"]
            WORKER["worker: celery"]
            BEAT["beat: celery"]
            PG[("postgres 16 + pgvector")]
            VK[("valkey 8")]
            MINIO[("minio :9000")]
            CLAM["clamav :3310 (optional)"]
        end
    end
    USER(("Browser")) -->|"HTTPS 443, or Cloudflare tunnel to :80"| CADDY
    CADDY -->|"/api/v1/* and /health"| API
    CADDY -->|"everything else"| WEB
    WEB -.->|"SSR fetch, INTERNAL_API_URL"| API
    API --> PG
    API --> VK
    API --> MINIO
    API -.->|"INSTREAM, if CLAMAV_HOST"| CLAM
    WORKER --> PG
    WORKER --> VK
    WORKER --> MINIO
    WORKER -->|"SMTP"| EXT["External SMTP"]
    BEAT --> VK
```

No custom Docker networks, resource limits (`mem_limit`, `cpus`), `read_only`, `cap_drop` or `no-new-privileges` settings were found in the compose files.

### 13.4 Dockerfiles

**`apps/api/Dockerfile`** (single stage, 32 lines, the same image for api, worker and beat):
- `python:3.11-slim`, plus `tesseract-ocr` and `build-essential`.
- Installs the `[dev]` extra, so pytest, ruff and mypy ship in the production image.
- Downloads the spaCy `en_core_web_sm` model.
- Runs as non-root uid 1000.
- Has no `HEALTHCHECK` instruction (health checks are defined in compose).

**`apps/web/Dockerfile`** (stages `deps` / `dev` / `build` / `prod`):
- `node:20-alpine`, Next `standalone` output, `USER node`.
- `NEXT_PUBLIC_API_URL` is a build argument, so it is baked into the client bundle.

### 13.5 Reverse proxy (Caddy)

- `Caddyfile` (domain with automatic Let's Encrypt): HSTS (1 year, `preload`), `X-Content-Type-Options`, `X-Frame-Options DENY`, `Referrer-Policy`, `Permissions-Policy`, and `-Server`. `/api/v1/*` and `/health` go to `api:8000`. Everything else goes to `web:3000`.
- `Caddyfile.tunnel` (the file actually selected by the local `.env`): HTTP on `:80` only, the same headers **minus HSTS**, and no `trusted_proxies`. Its own header text says: *"Quick Tunnel is temporary testing only — not suitable for confidential HR data without company security approval. URLs change every restart."* That conflicts with how the local deployment is configured (`APP_ENV=production`).
- Neither file sets a request body size limit, a CSP, or an access-log policy.
- The header comment in `Caddyfile.tunnel` refers to `CADDY_CONFIG`, but the variable actually used is `CADDYFILE` (stale comment).

### 13.6 Operational scripts

| Script | What it does | Observations |
|---|---|---|
| `scripts/backup.sh` | `pg_dump` plus a MinIO mirror. Optionally encrypts with openssl AES-256-CBC when `BACKUP_ENCRYPTION_KEY` is set. Prunes after `BACKUP_RETENTION_DAYS`. | MinIO mirror errors are swallowed (`|| true`). Backups stay on the same host. `BACKUP_ENCRYPTION_KEY` is **not** among the keys in the local `.env`, so backups are probably unencrypted (inferred). One dev dump exists under `backups/manual/` (git-ignored). |
| `scripts/restore.sh` | Stops worker and beat, runs `dropdb` and `pg_restore`. | api and web keep running, so `dropdb` will likely fail on active connections. The final message refers to a `--profile beat` that does not exist. |
| `scripts/generate-secrets.sh` | Generates random secrets. | Tracked. Contains no secrets. |
| `scripts/macos/*` | Quick-Tunnel LaunchAgent and `stack.sh`. | Targets a Mac host. |
| `Makefile` | `up`, `migrate`, `init-admin`, `reference-data`, test and lint targets. | Migrations are **manual**. The API container does not run Alembic on start. |

### 13.7 CI/CD (`.github/workflows/ci.yml`)

| Job | Steps |
|---|---|
| api | Python 3.11 → `pip install -e ".[dev]"` → `ruff check` → `ruff format --check` → `mypy` → `pytest --cov` → `alembic upgrade head`, `downgrade base`, `upgrade head` against a pgvector service container |
| web | Node → `npm ci` → lint → `format:check` → `typecheck` → `build` |

**Absent:** Playwright e2e, Docker image builds, dependency or vulnerability scanning, secret scanning, coverage threshold, deploy step, release tagging. There is no CD pipeline. Deployment is manual.

---

## 14. Environment Configuration

Names below come from `.env.example`, `.env.production.example`, `core/config.py`, `docker-compose*.yml`, scripts and web sources. **No real value was read or printed.** The local `.env` was inspected only for **non-secret flags** (e.g. `APP_ENV`, the feature flags) and for key names. Example values are format placeholders.

| Variable | Used By | Purpose | Required | Example Format |
|---|---|---|---|---|
| `APP_ENV` | api, worker | `development`, `test`, `staging` or `production`. Production enables the hardening validator. | Yes (default `development`) | `production` |
| `APP_VERSION` | api | Reported by `/health` | No | `0.1.0` |
| `APP_NAME` | api | App title | No | `HR Portal API` |
| `LOG_LEVEL` | api, worker | Log verbosity | No | `INFO` |
| `ORG_NAME` | api | Fallback organization display name | No | `Acme Corp` |
| `WEB_BASE_URL` | api | Browser base URL used in emailed links | Yes (prod) | `https://hr.example.com` |
| `CORS_ORIGINS` | api | Comma-separated allowed origins. Production rejects `localhost` and `*`. | Yes (prod) | `https://hr.example.com` |
| `DATABASE_URL` | api, worker, alembic | Async SQLAlchemy URL. The sync URL for Celery is derived. | **Yes** | `postgresql+asyncpg://user:<pw>@postgres:5432/db` |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | postgres container, compose | Database bootstrap. The password is **not** validated by the production hardening. | Yes | `hr` / `<strong-secret>` / `hr_portal` |
| `POSTGRES_PORT` | dev compose | Host port | No | `5432` |
| `REDIS_URL` | api, worker | Valkey db0 | **Yes** | `redis://redis:6379/0` |
| `REDIS_PORT` | dev compose | Host port | No | `6379` |
| `CELERY_BROKER_URL` | worker, beat, api | Broker. Falls back to `REDIS_URL`. | No | `redis://redis:6379/1` |
| `CELERY_RESULT_BACKEND` | worker | Results. Falls back to `REDIS_URL`. | No | `redis://redis:6379/2` |
| `JWT_SECRET` | api | HS256 signing key. Production requires ≥32 characters and not a placeholder. | **Yes** | `<random ≥32 chars>` |
| `JWT_ALGORITHM` | api | Algorithm | No (`HS256`) | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | api | Access TTL | No (15) | `15` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | api | Refresh TTL | No (7) | `7` |
| `PASSWORD_RESET_EXPIRE_MINUTES` | api | Reset-link TTL | No (30) | `30` |
| `MAX_FAILED_LOGINS` / `LOCKOUT_MINUTES` | api | Lockout policy | No (5 / 15) | `5` / `15` |
| `LOGIN_LIMIT_PER_15_MIN` | api | Per-IP login limit | No (30) | `30` |
| `API_RATE_LIMIT_PER_MINUTE` | api | Global per-IP limit. `0` disables. | No (300) | `300` |
| `TRUST_PROXY_HEADERS` | api | Trust `X-Forwarded-For`. Only safe behind your own proxy. | No (false) | `true` |
| `COOKIE_SECURE` | api | Secure refresh cookie. Forced on in production. | No | `true` |
| `CV_DOWNLOAD_VIA_API` | api | Serve CV downloads through the API | No (true) | `true` |
| `CLAMAV_HOST` / `CLAMAV_PORT` | api | Optional virus scanning. Empty disables it. | No | `clamav` / `3310` |
| `RETENTION_REJECTED_DAYS` | beat, worker | Anonymize rejected candidates after N days. `0` disables. | No (0) | `0` |
| `S3_ENDPOINT_URL` | api, worker | Internal storage endpoint | **Yes** | `http://minio:9000` |
| `S3_PUBLIC_ENDPOINT_URL` | api | Browser-reachable endpoint, used only if `CV_DOWNLOAD_VIA_API=false` | No | `https://files.example.com` |
| `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` | api, worker | Storage credentials. Production rejects placeholders. | **Yes** | `<id>` / `<secret>` |
| `S3_BUCKET` / `S3_REGION` | api, worker | Bucket and region | No (`cvs` / `us-east-1`) | `cvs` / `us-east-1` |
| `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | minio, minio-init | MinIO admin credentials. Not validated by the hardening. | Yes (compose) | `<user>` / `<secret>` |
| `MINIO_API_PORT` / `MINIO_CONSOLE_PORT` | dev compose | Host ports | No | `9000` / `9001` |
| `SMTP_HOST` / `SMTP_PORT` | worker | Mail server | Yes (to send mail) | `smtp.example.com` / `587` |
| `SMTP_USER` / `SMTP_PASSWORD` | worker | SMTP auth | No | `<user>` / `<secret>` |
| `SMTP_USE_TLS` | worker | STARTTLS | No | `true` |
| `SMTP_FROM_EMAIL` / `SMTP_FROM_NAME` | worker | Sender | No | `no-reply@example.com` / `HR Portal` |
| `MAILPIT_SMTP_PORT` / `MAILPIT_UI_PORT` | dev compose | Dev mail ports | No | `1025` / `8025` |
| `ENABLE_PUBLIC_CAREERS` / `ENABLE_INTERVIEWS` / `ENABLE_OFFERS` / `ENABLE_REQUISITIONS` / `ENABLE_AUDIT_UI` | api (and exposed to web through `/config`) | Optional-module flags | No (all `false`) | `false` |
| `NEXT_PUBLIC_API_URL` | web build | API base used by the browser. **Baked at build time.** | No | `` (empty = same origin) |
| `INTERNAL_API_URL` | web server, `next.config.mjs` | Server-side API address for rewrites and SSR | Yes in Docker | `http://api:8000` |
| `API_PORT` / `WEB_PORT` | dev compose | Host ports | No | `8001` / `3000` |
| `DOMAIN` / `ACME_EMAIL` | caddy | TLS host name and Let's Encrypt contact | Yes (prod with `Caddyfile`) | `hr.example.com` / `ops@example.com` |
| `CADDYFILE` | prod compose | Selects `Caddyfile` or `Caddyfile.tunnel` | No | `Caddyfile.tunnel` |
| `BACKUP_RETENTION_DAYS` | backup.sh | Days to keep backups | No (14) | `14` |
| `BACKUP_ENCRYPTION_KEY` | backup.sh | Optional passphrase (≥32 chars) | No | `<passphrase>` |
| `BACKUP_ROOT` | backup.sh | Backup directory | No | `backups/nightly` |
| `E2E_PASSWORD`, `E2E_ENABLE_PUBLIC_CAREERS`, `E2E_DIR`, `MAILPIT_URL`, `PLAYWRIGHT_BASE_URL`, `CI` | Playwright / e2e compose | Test configuration | Test only | – |

**Observations**
- `_harden_production` validates the JWT secret, the CORS origins and the S3 keys. It does **not** check `POSTGRES_PASSWORD`, `MINIO_ROOT_PASSWORD`, SMTP credentials, or `WEB_BASE_URL`. The `http://` branch for `WEB_BASE_URL` is an empty `pass`.
- `.env.example` ships weak placeholders (`change-me`, `change-me-minio`). They are tolerated outside production.
- The local `.env` has `APP_ENV=production`, `CADDYFILE=Caddyfile.tunnel` and a header "Recovered from running container… do not commit". That is a **production-shaped** configuration in the dev checkout. Running the dev `docker-compose.yml` with this file would mix production settings into a bind-mounted dev stack.
- `.env` is git-ignored (`.env`, `.env.*`, with `.env.example` kept by an exception). `.recovery/env-from-container.env` is **not** matched (S-03).
- `apps/web/.dev.vars` is tracked. It holds only the non-secret `INTERNAL_API_URL` key and a "never put secrets here" comment.

---

## 15. Security Audit

Severity follows exploitability and impact **in this codebase's default and shipped configuration**. Items depend on an optional module only when noted. "Verified" means seen in source or tool output. Nothing was exploited or tested dynamically.

### 15.1 Findings summary

| ID | Severity | Title | Confidence |
|---|---|---|---|
| S-01 | High | Next.js 14.2.35 has open advisories (`npm audit`: critical) | Verified (version); reachability partly unverified |
| S-02 | Medium | Offers module: no org, record or status checks | Verified |
| S-03 | Medium | `.recovery/` env dump is untracked but not git-ignored | Verified |
| S-04 | Medium | Global search ignores record-level scope for candidates | Verified |
| S-05 | Medium | Anonymization leaves CV files and parsed PII | Verified |
| S-06 | Medium | Retention job leaves PII, may abort, and its audit rows are invisible | Verified |
| S-07 | Medium | Public apply overwrites existing candidates by email | Verified |
| S-08 | Medium | Rate limiting behind the Quick Tunnel may collapse to one bucket | Inferred |
| S-09 | Low | Bulk `tag` / `shortlist` skip job-access checks | Verified |
| S-10 | Low | Candidate email accepts an arbitrary `to` address | Verified |
| S-11 | Low | Requisition workflow has no state or ownership checks | Verified |
| S-12 | Low | Interview panel members are not validated against the org | Verified |
| S-13 | Low | Access tokens survive logout. No CSRF token (mitigated). | Verified |
| S-14 | Low | No request-size limit at the proxy. Whole files are read into memory. | Verified |
| S-15 | Low | Download tokens in the URL are reusable for 300 s | Verified |
| S-16 | Low | No CSP or security headers on web responses (tunnel Caddyfile also lacks HSTS) | Verified |
| S-17 | Low | `Content-Disposition` filename is not stripped of CR/LF | Inferred |
| S-18 | Low | Public `/health` reports the version and dependency status | Verified |
| S-19 | Low | Container hardening gaps (dev tools in the prod image, `latest` tags, no limits) | Verified |
| S-20 | Low | PII transits and persists in Redis (Celery payloads) | Verified |
| S-21 | Low | Backups are on the same host, probably unencrypted, and failures are swallowed | Verified / Inferred |
| S-22 | Low | Quick Tunnel deployment contradicts the repo's own guidance | Verified |
| S-23 | Info | Mutation audit coverage is partial | Verified |
| S-24 | Info | MFA not implemented. Argon2 uses library defaults. | Verified |
| S-25 | Info | Tracked build artifacts and `.dev.vars` | Verified |

### 15.2 Details

**S-01 · High · Next.js dependency advisories**
- *Affected:* `apps/web/package.json` → `next@14.2.35` (lockfile). Transitive `postcss`, plus dev-only `playwright` and `@playwright/test`.
- *Evidence:* `npm audit --omit=dev` reported 4 vulnerabilities (1 critical, 3 high). The full audit reported 14 (2 critical, 6 high, 6 moderate). The `next` advisory range is `<=16.3.0-preview.10`. The titles cover an image-optimizer RCE, a server-action DoS, a rewrites SSRF and cache confusion.
- *Applicability (partial):* the app has no `next/image` use and no server actions. It does use `rewrites`, but with a fixed `INTERNAL_API_URL` destination. In production Caddy handles `/api/v1`. Whether each advisory is reachable here was **not** established.
- *Impact:* possible DoS, SSRF or code-execution classes, depending on the advisory.
- *Remediation:* plan a supported-Next upgrade (a major bump, tested), add `npm audit` to CI, and review each advisory against the used features.

**S-02 · Medium (module off by default) · Offers lifecycle lacks checks**
- *Affected:* `apps/api/app/services/offers.py` (`submit_for_approval`, `approve_offer`, `send_offer`, `accept_offer`) and `routers/offers.py`.
- *Evidence:* these functions fetch the offer with `session.get(Offer, offer_id)` and apply no `org_id`, `can_access_job` or current-status check. `approve_offer` sets APPROVED regardless of status and ignores `approval_chain`. `accept_offer` marks the application HIRED, decrements `jobs.openings` and can set the job to FILLED, for an offer of **any** status including DRAFT. `approve` is allowed for `hiring_manager`.
- *Impact:* an authenticated user with the role can approve or accept any offer UUID, and can skip approval states. UUIDs are unguessable, so the practical risk depends on who can learn them. There is no UI, and the module defaults to off.
- *Remediation:* add org and job-access checks, a state machine (DRAFT → PENDING → APPROVED → SENT → ACCEPTED), approver identity checks from `approval_chain`, and audit entries.

**S-03 · Medium · Untracked, un-ignored environment dump**
- *Affected:* `.recovery/env-from-container.env` (and the scripts beside it).
- *Evidence:* `git status` shows `?? .recovery/`. `git check-ignore` returns nothing for the path. The file's header says "Recovered from running container hr-portal-prod-api-1 — do not commit". Its key list matches the production variables, including `JWT_SECRET`, `POSTGRES_PASSWORD`, `MINIO_ROOT_PASSWORD`, `S3_SECRET_ACCESS_KEY` and `SMTP_PASSWORD`. **Values were not read.**
- *Impact:* an accidental `git add -A` and push would publish production secrets. If so, every one would need rotation.
- *Remediation:* move the directory out of the repository or add `.recovery/` to `.gitignore`. Rotate the secrets if the directory was ever shared or synced.
- *Related:* the local `.env` holds the same production-shaped values. It is correctly ignored.

**S-04 · Medium · Global search lacks record-level scope**
- *Affected:* `apps/api/app/services/search.py` (`global_search`), exposed at `GET /api/v1/search` to **any active user**.
- *Evidence:* the candidate query filters on `org_id` and `deleted_at` only (and returns `label`, `email` and an `href`; the phone number is matchable but not returned). The job query is scoped with `scope_jobs_query`; the candidate query is not. This contradicts requirement AUTH-06 and the `ensure_job_access` pattern used elsewhere (`candidate_timeline`, `list_notes`).
- *Impact:* hiring managers and interviewers can discover the name and email of candidates (and probe for phone numbers by search) for jobs they are not on.
- *Remediation:* join through `applications` and `job_access_clause`, mirroring `candidate_timeline`.

**S-05 · Medium · Anonymization is incomplete**
- *Affected:* `apps/api/app/services/compliance.py` → `anonymize_candidate`.
- *Evidence:* it rewrites core candidate fields, but does not touch the CV objects in storage, `parsed_profiles.raw_text` and `.data`, `current_title`, `tags`, the CTC fields, `email_logs` bodies, notes or cover letters.
- *Impact:* personal data remains recoverable, so a "right to erasure" claim would not hold.
- *Remediation:* define the erasure scope, delete the files, and null or hash the parsed and free-text fields. Add a test.

**S-06 · Medium · Retention job gaps**
- *Affected:* `apps/api/app/services/retention.py`.
- *Evidence:* it deletes the stored objects but keeps the `Document` rows and parsed text. It catches only `OSError`, so a boto `ClientError` aborts the entire run. Its audit rows have `actor_id=None`, and `list_audit_logs` uses an inner join to `users`, so those rows never appear in the audit viewer. The job is disabled today (`RETENTION_REJECTED_DAYS=0`).
- *Impact:* partial erasure, an unreliable scheduled run, and invisible audit evidence once enabled.
- *Remediation:* catch `ClientError`, process per candidate, scrub parsed text, and use an outer join with a "system" actor.

**S-07 · Medium (when public careers is enabled) · Public apply upsert**
- *Affected:* `apps/api/app/services/applications.py` → `_upsert_candidate`, `routers/public_jobs.py`.
- *Evidence:* an unauthenticated form post for an existing email overwrites profile fields on the existing candidate and resets consent fields. The rate limit uses `request.client.host` (5 per hour), not `client_ip()`.
- *Impact:* anyone who knows a candidate's email can alter that candidate's stored data. An attacker cannot read it.
- *Remediation:* only fill empty fields, or store the submission as a separate application snapshot. Use `client_ip()` for the limit.

**S-08 · Medium · Client IP behind the Cloudflare Tunnel (inferred)**
- *Affected:* `Caddyfile.tunnel`, `core/net.py`, the compose `--forwarded-allow-ips "*"` setting.
- *Evidence:* the tunnel Caddyfile has no `trusted_proxies` configuration. `client_ip()` trusts the first `X-Forwarded-For` entry when `TRUST_PROXY_HEADERS` is true. If Caddy overwrites or drops the header, all clients look like one address.
- *Impact:* the login, API and apply rate limits would be shared by all users, so a single abuser could lock out others, or the limits would not protect individual sources. A spoofed header could also bypass the limits if Caddy passes it through. Not tested at runtime.
- *Remediation:* configure `trusted_proxies` for Cloudflare and use `CF-Connecting-IP`, or replace the Quick Tunnel with a named tunnel or direct TLS.

**S-09 · Low · Bulk actions skip access checks**
- *Affected:* `services/bulk.py` (`tag`, `shortlist`).
- *Evidence:* `shortlist` calls `session.get(Application, id)` and sets the flag without an org or job-access check. `tag` checks the org only. Callers must be Editors.
- *Impact:* low in a single-tenant deployment (Editors see all org jobs anyway). It breaks isolation if multi-tenancy is ever used.

**S-10 · Low · Arbitrary email recipient**
- *Affected:* `services/emails.py` → `send_candidate_email`. An Editor can set any `to` address, so the server's SMTP identity can be used to mail arbitrary recipients. Only an `ActivityLog` entry is written, not an audit log.

**S-11 · Low (module off) · Requisitions**
- *Affected:* `services/requisitions.py`. `approve_requisition` has no state-transition check and permits self-approval. `submit_requisition` checks neither ownership nor status. Roles allowed include recruiters and hiring managers.

**S-12 · Low (module off) · Interviews**
- *Affected:* `services/interviews.py` → `create_interview`. `panel_user_ids` are not checked for org or activity, and an email is sent to whichever user exists. `submit_scorecard` correctly requires panel membership. Interview-score blinding (INT-04) is implemented in `interview_summary`.

**S-13 · Low · Token lifecycle and CSRF**
- Logout revokes only the refresh token. The access token remains valid for up to 15 minutes. There is no CSRF token. This is mitigated, since API calls use a Bearer header (not a cookie), and the refresh cookie is `SameSite=Lax` with `path=/api/v1/auth`. A same-site attacker can still force a logout or a refresh.

**S-14 · Low · Upload and memory handling**
- Caddy has no `request_body` limit, and multipart parsing completes before the 5 MB check. `documents.get_document_content` reads whole files into memory. `parse_cv_preview` and `ClamAV` run on the event loop (see §16).

**S-15 · Low · Download token in query string**
- A 300 s JWT in `?token=` is reusable within the window and can appear in browser history or intermediary logs. Caddy has no access-log configuration in the shipped files, so proxy logging is not expected by default.

**S-16 · Low · Missing web security headers**
- Next sets none. The prod Caddyfile adds the basic set (HSTS, nosniff, frame deny). It does not add a CSP. The tunnel Caddyfile omits HSTS. The API sets a CSP in production only.

**S-17 · Low · Header injection hardening (inferred)**
- `Content-Disposition` uses the stored file name with only the double-quote removed. A name containing CR/LF would be rejected by the HTTP layer (likely a 500) rather than injected. Not tested.

**S-18 · Low · Public health endpoint**
- `GET /health` is unauthenticated and reports the version and the DB and Redis status. It does not check MinIO or Celery.

**S-19 · Low · Container hardening** (see §13.4)
- The production API image includes dev dependencies and `build-essential`. `minio` and `mailpit` use `:latest`. There are no resource limits, read-only root or capability drops. Dev compose publishes Postgres, Valkey (no password) and MinIO to the host.

**S-20 · Low · PII in Redis**
- `send_email.delay(to, subject, body)` places the recipient and body (including password-reset links) in the broker, persisted by AOF until consumed. The dev compose also exposes this Valkey instance without authentication.

**S-21 · Low · Backups**
- See §13.6. Same-host storage, a swallowed mirror failure and (probably) no encryption mean a host loss or a stolen disk exposes or destroys everything.

**S-22 · Low (operational) · Quick Tunnel in production**
- The repo's own `Caddyfile.tunnel` and `docs/CLOUDFLARE-TUNNEL-SETUP.md` describe Quick Tunnel as "temporary testing only", with URLs that change on restart. The local `.env` uses it with `APP_ENV=production` and real-looking data keys.

**S-23 · Info · Audit coverage**
- `write_audit` is called in auth, users, org, exports, candidate delete, drafts, compliance, retention and CLI paths (about 35 references). Mutations on **jobs, applications (stage moves), candidate edits, notes, emails, documents, ratings and scoring weights** write only `ActivityLog`, or nothing. This falls short of the project rule "audit/activity log entry for mutations" for the `audit_logs` table.

**S-24 · Info · Authentication hardening**
- `mfa_secret` is unused and there is no MFA. Argon2 uses `argon2-cffi` defaults. There is no password-history or breach check. Password policy is 12+ characters with 3 of 4 classes.

**S-25 · Info · Repository hygiene**
- 602 generated files under `apps/web/.cloudflare/` (18 MB) and `apps/web/.dev.vars` are tracked. A scan of tracked files for private keys, JWTs and cloud-key patterns found **no** real secrets. Only the placeholders in `.env.example` and `.env.production.example` matched. `.env` and `backups/` are ignored.

### 15.3 Controls verified as working (positive findings)

| Control | Evidence |
|---|---|
| SQL injection | All queries use SQLAlchemy expressions. `text()` is used only for constants (`SELECT 1`, a sequence reset). Search uses `icontains(..., autoescape=True)`. |
| SSRF | The API makes no outbound HTTP requests to user-supplied URLs. The web server fetches only `INTERNAL_API_URL`. |
| Path traversal | Storage keys are built from UUIDs. Uploaded names go through `PurePath(...).name`. |
| Unsafe deserialization / exec | No `pickle`, `yaml.load`, `eval`, `exec`, `subprocess` or `os.system` in `app/`. Celery uses JSON. |
| Open redirect | The login `?next=` is validated as a same-site relative path. |
| XSS | No `dangerouslySetInnerHTML`. URLs rendered as hrefs are validated server-side. |
| User enumeration | A dummy hash on unknown email. Uniform forgot-password response. |
| Password reset | Tokens are bound to a password fingerprint, so they are single-effective. |
| File upload | Magic-byte validation, a size cap, an optional AV scan, UUID keys, a private bucket. |
| Production config | The validator refuses weak JWT secrets, localhost CORS and placeholder S3 keys. |
| Secrets in git | None found in tracked files (pattern scan, §S-25). |
| PII in logs | `logger.*` calls log IDs and error types. No emails, names or phone numbers found in log calls. |
| Network exposure (prod compose) | Only Caddy publishes ports. |

---

## 16. Performance Analysis

No load test, profile or benchmark was run against a live stack (no Postgres or Docker available). Findings come from reading the code. Timings, where given, were measured locally on the pure CV engine only.

| ID | Finding | Evidence | Impact | Confidence |
|---|---|---|---|---|
| P-1 | **CPU-bound CV parsing runs on the event loop.** `parse_cv_preview` calls `extract_text` (pdfplumber, possibly OCR) and `RuleBasedParser.parse` directly inside an `async def`. It is used by `POST /candidates/parse-cv` and `POST /candidates/drafts/{id}/files`, and by the reprocess fallback when the broker is down. | `services/analysis.py` (≈ line 446), `services/candidate_drafts.py` (≈ line 158). Only `quick_fill` uses `asyncio.to_thread`. | Each parse stalls every other request on that process. OCR on a scanned PDF could stall for seconds. | Verified (code) |
| P-2 | **Blocking ClamAV socket on the event loop.** `validate_cv` is synchronous and calls `socket.create_connection(timeout=30)` and `settimeout(60)`. Every upload path calls it from async handlers. | `services/clamav.py`, `cv_validation.py` | Up to 30–60 s stall per upload when ClamAV is configured and slow. Currently unconfigured (`CLAMAV_HOST` empty). | Verified (code) |
| P-3 | **One API process.** The prod command is `uvicorn app.main:app …` with no `--workers`. | `docker-compose.prod.yml:116` | P-1 and P-2 block the whole API. No parallelism across CPU cores. | Verified |
| P-4 | **`spacy.load()` on every parse.** `parser._load_nlp()` has no cache, and `RuleBasedParser.parse` calls it once per CV. The Quick Fill module does cache (`_NLP_CACHE`). | `cv_engine/parser.py:551` and `:792` | Each parse reloads a model, which costs well over 100 ms and extra memory. The size of the effect is an **estimate**: the model is not installed in the local venv, so it could not be measured here. | Verified (code) / Unmeasured (cost) |
| P-5 | **Single worker, single queue, concurrency 1 in prod.** | `docker-compose.prod.yml:127` | CV processing, retention and password-reset or notification emails share one slot. A slow CV delays email. There are no time limits, so one hung task blocks the worker until it ends. | Verified |
| P-6 | **Whole files in memory.** `get_document_content`, the upload path and exports read entire objects. The cap is 5 MB for CVs, and 5,000 rows for Excel. | `services/documents.py`, `excel_export.py` | Fine at low concurrency, but grows with it. | Verified |
| P-7 | **Bulk actions are per-row.** Each `move_stage` or `reject` loads rows and commits separately. `reject` re-reads the stage list for every id. Up to 100 ids. | `services/bulk.py` | About 100× round trips, not atomic (earlier items stay applied if a later one fails). | Verified |
| P-8 | **Kanban board is not paginated.** `get_board` loads all applications of a job. | `services/applications.py:634` | Slow on jobs with thousands of applicants. | Verified (code) |
| P-9 | **Search may not use the trigram indexes.** `similarity(...) > threshold` is a function call, not the `%` operator, so it cannot use a GIN trigram index. It ORs with `ILIKE` on `email` and `phone`, which have no trigram index. | `services/search.py`, `alembic` index list | Likely sequential scans on `candidates`. Fine for thousands of rows. | Inferred |
| P-10 | **Default DB pool.** `create_async_engine(url, pool_pre_ping=True)`, with SQLAlchemy defaults (pool 5, overflow 10). | `core/db.py:11` | OK for one process. It would need tuning if workers are added. | Verified |
| P-11 | **No data caching.** The dashboard aggregates live per request, and notifications poll every 30 s per open tab. | `hooks`, `services/analytics.py` | OK at small scale. | Verified |
| P-12 | **Stale scores after editing job requirements.** Nothing enqueues `rescore_job` when requirements change, and no UI calls the rescore endpoint. | `services/jobs.py`, `routers/jobs.py:103` | Functional rather than speed: match scores stay out of date until each CV is reprocessed. | Verified |
| P-13 | **Front-end bundle size not measured.** `next build` was not run. Large single components exist (`add-candidate-form.tsx` 1,246 lines). `recharts` is imported on the dashboard. | – | Unable to verify | Unable to verify |

**Resource sizing (inferred).** The stack runs about 9 containers (postgres, valkey, minio, api, worker, beat, web, caddy, plus optional ClamAV, which needs roughly 1–2 GB RAM by the vendor's guidance). The spaCy model, Tesseract and pdfplumber add memory to each Python process. **Actual memory and CPU were not measured.**

---

## 17. Testing and Code Quality

### 17.1 Test inventory (verified)

| Layer | Tooling | Contents |
|---|---|---|
| API unit / integration | pytest, pytest-asyncio (`asyncio_mode=auto`), httpx | 22 test modules in `apps/api/tests/` plus 11 in `tests/cv_engine/`. **285 test functions.** DB-backed tests need Postgres, Redis and MinIO. |
| CV engine | pytest | Parser, ATS, matcher, skills, quick-fill (extractors, accuracy, normalization). Golden CV fixtures (PDF/DOCX/TXT) and label JSON under `tests/golden/`. |
| Web E2E | Playwright 1.49 | 9 spec files: 7 functional (`accounts`, `candidate-delete`, `candidate-drafts`, `features`, `hiring-flow`, `portal-flows`, `quick-fill`) and 2 screenshot specs. |
| Web unit | none | `lib/cv-autofill.test.mjs` exists but is not wired into any npm script. |

**Coverage gaps (verified by listing test modules):**
- **Interviews, offers and requisitions** are tested only for "returns 404 when the flag is off" (`test_org_settings.py`). Their logic has no tests.
- The **documents router** is covered only for `download-url` (`test_apply.py`). Rename, delete, content streaming and reprocess are not tested.
- The orphan-storage and draft cleanups have tests. The **retention job** has none, and neither do the Celery task wrappers or the middleware stack as such. `test_rbac.py` and `test_auth.py` cover authorization and login.
- No web component or unit tests.
- No coverage threshold is enforced. `pytest --cov` runs in CI without `--cov-fail-under`.

### 17.2 What was run during this audit

| Check | Result |
|---|---|
| `pytest` on the pure subset (`tests/cv_engine`, `test_production_settings.py`, `test_linkedin_url.py`) | **695 passed** in 2.85 s |
| `pytest` on DB-backed tests | **Not run** (no Postgres, Redis or MinIO; Docker inaccessible) |
| `ruff check` (local ruff 0.17.6) | **15 errors**: `parser.py` (PLR0911, PLR0912, SIM102, SIM103, SIM114), `schemas/application.py` (PLC0415 ×2), `analysis.py` (I001), `candidate_actions.py` (PLR0912), `cv_processing.py` (PLC0415), `tests/test_production_settings.py` (S106 ×4) |
| `ruff format --check` | 6 files would be reformatted |
| `mypy` (strict; run with `--python-version 3.12` because the repo's 3.11 setting fails on a numpy stub in the 3.12 venv) | **7 errors in 4 files**: `parser.py` 433/435 and `documents.py:50` (`no-any-return`), 3 `arg-type` in `test_autofill_confidence_gate.py`, 1 `misc` in `test_quick_fill_input_cleaning.py` |
| `tsc --noEmit` | **Clean** |
| `next lint` | **No warnings or errors** |
| `prettier --check` | 372 files fail: 347 are `.cloudflare` build output and **25 are real source files**. `format:check` in CI would likely fail. |
| `npm audit --omit=dev` | 4 vulnerabilities (1 critical, 3 high); see S-01 |
| `pip-audit` | **Not available and not installed** (no installs allowed). Python CVEs are unverified. |
| `alembic heads` | Single head `20261125_0012` |

**Caveat:** ruff and mypy were run with the **locally installed** tool versions (ruff 0.17.6, mypy 1.20.2, Python 3.12). CI installs the declared ranges on Python 3.11, which may resolve differently. So whether CI fails today is **inferred**, not observed.

### 17.3 Code quality observations

- Strict typing is the norm (mypy strict, TypeScript strict with `noUncheckedIndexedAccess`). `no any` holds in the web sources checked by `tsc` and eslint.
- The ruff rule-set is broad (E, W, F, I, B, UP, N, S, ASYNC, C4, SIM, RUF, PL) with many per-file ignores.
- Large, complex functions: `RuleBasedParser.parse` (`noqa: C901, PLR0912`), `add-candidate-form.tsx` (1,246 lines), `types/api.ts` (941), `job-form.tsx` (793), `candidate-filters.tsx` (724).
- `except Exception` appears in a few best-effort paths (email queueing, analytics). They are logged in most places, but one in `analytics.overview` is silent.
- Documentation is plentiful (`docs/*`), but several docs are aspirational (embeddings, vector columns, an LLM parser).

---

## 18. Dependency Inventory

Python has **no lock file**: only version ranges in `pyproject.toml`. The "installed" column shows the local `.venv`, not necessarily what Docker or CI resolves. Web versions come from `package-lock.json` (546 lock entries: 208 prod, 328 dev, 33 optional).

#### Python (`apps/api/pyproject.toml`)

| Package | Declared range | Group | Installed in local `.venv` |
|---|---|---|---|
| `fastapi` | `>=0.115,<1.0` | runtime | 0.165.0 |
| `uvicorn[standard]` | `>=0.32,<1.0` | runtime | 0.54.0 |
| `pydantic` | `>=2.9,<3.0` | runtime | 2.14.4 |
| `pydantic-settings` | `>=2.6,<3.0` | runtime | 2.16.3 |
| `sqlalchemy[asyncio]` | `>=2.0.36,<2.1` | runtime | 2.0.58 |
| `asyncpg` | `>=0.30,<1.0` | runtime | 0.32.0 |
| `alembic` | `>=1.14,<2.0` | runtime | 1.20.1 |
| `celery[redis]` | `>=5.5,<6.0` | runtime | 5.7.0 |
| `redis` | `>=6.1,<8.0` | runtime | 7.4.1 |
| `argon2-cffi` | `>=23.1,<26.0` | runtime | 25.1.0 |
| `pyjwt` | `>=2.10,<3.0` | runtime | 2.15.1 |
| `email-validator` | `>=2.2,<3.0` | runtime | 2.4.0 |
| `python-multipart` | `>=0.0.18,<1.0` | runtime | 0.0.34 |
| `boto3` | `>=1.35.0,<1.36` | runtime | 1.35.99 |
| `pdfplumber` | `>=0.11,<1.0` | runtime | 0.11.9 |
| `pypdf` | `>=5.1,<7.0` | runtime | 6.21.4 |
| `pypdfium2` | `>=4.30,<6.0` | runtime | 5.15.2 |
| `python-docx` | `>=1.1,<2.0` | runtime | 1.2.0 |
| `pytesseract` | `>=0.3,<1.0` | runtime | 0.3.13 |
| `Pillow` | `>=10.0,<12.0` | runtime | 11.3.0 |
| `spacy` | `>=3.7,<4.0` | runtime | 3.8.18 |
| `scikit-learn` | `>=1.5,<2.0` | runtime | 1.9.1 |
| `psycopg[binary]` | `>=3.2,<4.0` | runtime | 3.3.9 |
| `reportlab` | `>=4.2,<5.0` | runtime | 4.5.1 |
| `openpyxl` | `>=3.1,<4.0` | runtime | 3.1.5 |
| `pytest` | `>=8.3,<9.0` | dev | 8.4.2 |
| `pytest-asyncio` | `>=0.24,<1.0` | dev | 0.26.0 |
| `pytest-cov` | `>=6.0,<7.0` | dev | 6.3.0 |
| `httpx` | `>=0.27,<1.0` | dev | 0.28.1 |
| `ruff` | `>=0.8,<1.0` | dev | 0.17.6 |
| `mypy` | `>=1.13,<2.0` | dev | 1.20.2 |
| `celery-types` | `>=0.22` | dev | 0.26.0 |
| `types-Pillow` | `>=10.0` | dev | 10.2.0.20240822 |

#### Web (`apps/web/package.json`, versions from `package-lock.json`)

| Package | Declared | Group | Locked |
|---|---|---|---|
| `@dnd-kit/core` | `^6.3.1` | runtime | 6.3.1 |
| `@dnd-kit/sortable` | `^10.0.0` | runtime | 10.0.0 |
| `@dnd-kit/utilities` | `^3.2.2` | runtime | 3.2.2 |
| `@hookform/resolvers` | `^7.0.7` | runtime | 7.0.7 |
| `@radix-ui/react-dialog` | `^1.1.6` | runtime | 1.1.6 |
| `@radix-ui/react-dropdown-menu` | `^2.2.1` | runtime | 2.2.1 |
| `@radix-ui/react-popover` | `^1.3.1` | runtime | 1.3.1 |
| `@radix-ui/react-slot` | `^1.1.0` | runtime | 1.5.0 |
| `@radix-ui/react-tabs` | `^1.2.1` | runtime | 1.2.1 |
| `@tanstack/react-query` | `^5.62.0` | runtime | 5.108.1 |
| `class-variance-authority` | `^0.7.1` | runtime | 0.7.1 |
| `clsx` | `^2.1.1` | runtime | 2.1.1 |
| `lucide-react` | `^0.460.0` | runtime | 0.460.0 |
| `next` | `14.2.35` | runtime | 14.2.35 |
| `next-themes` | `^0.4.6` | runtime | 0.4.6 |
| `react` | `^18.3.1` | runtime | 18.3.1 |
| `react-dom` | `^18.3.1` | runtime | 18.3.1 |
| `react-hook-form` | `^7.92.0` | runtime | 7.92.0 |
| `recharts` | `^3.11.0` | runtime | 3.11.0 |
| `sonner` | `^1.7.4` | runtime | 1.7.4 |
| `tailwind-merge` | `^2.5.5` | runtime | 2.6.2 |
| `tailwindcss-animate` | `^1.0.7` | runtime | 1.0.7 |
| `zod` | `^4.6.7` | runtime | 4.6.7 |
| `@playwright/test` | `^1.49.1` | dev | 1.49.1 |
| `@types/node` | `^20.17.0` | dev | 20.19.43 |
| `@types/react` | `^18.3.12` | dev | 18.3.31 |
| `@types/react-dom` | `^18.3.1` | dev | 18.3.7 |
| `@typescript-eslint/eslint-plugin` | `^7.18.0` | dev | 7.18.0 |
| `@typescript-eslint/parser` | `^7.18.0` | dev | 7.18.0 |
| `autoprefixer` | `^10.4.20` | dev | 10.7.0 |
| `eslint` | `^8.57.1` | dev | 8.57.1 |
| `eslint-config-next` | `14.2.35` | dev | 14.2.35 |
| `eslint-config-prettier` | `^9.1.0` | dev | 9.1.2 |
| `postcss` | `^8.4.49` | dev | 8.5.33 |
| `prettier` | `^3.4.1` | dev | 3.10.1 |
| `prettier-plugin-tailwindcss` | `^0.6.9` | dev | 0.6.14 |
| `tailwindcss` | `^3.4.15` | dev | 3.4.19 |
| `typescript` | `^5.7.2` | dev | 5.9.3 |

**Dependency findings**

| # | Finding | Severity |
|---|---|---|
| DEP-1 | `next@14.2.35` has advisories (S-01). `postcss` through next, plus dev-only `playwright`/`@playwright/test`. | High |
| DEP-2 | No Python lock file. Builds are not reproducible, and a new major-range release can change behaviour. | Medium |
| DEP-3 | `boto3` is pinned `<1.36` (1.35.99). That is an old line and may lack newer S3 features and fixes. | Low |
| DEP-4 | The local `node_modules` has drifted from the lockfile (React 19.x, `@types/react` 19.x, many extraneous `@vinext/*`, `@cloudflare/*`, `@vitejs/*`, `@rolldown/*`). The lockfile and Docker use React 18.3.1 on Node 20, while local Node is v26.12.0. Local `tsc` and `eslint` results might therefore differ from CI. | Medium |
| DEP-5 | `@dnd-kit/sortable` is declared but never imported. | Info |
| DEP-6 | `apps/web/.npmrc` sets `legacy-peer-deps=true`, which hides peer-dependency conflicts. | Low |
| DEP-7 | pip-audit and the Python advisory status were **not checked**. | Unable to verify |
| DEP-8 | `ruff >=0.8,<1.0` and `mypy` float. New releases can break the CI lint. The local ruff 0.17.6 already flags 15 issues. | Low |
| DEP-9 | Licences are documented in `docs/LICENSES.md`. The licence texts of individual packages were **not** independently verified. | Unable to verify |

---

## 19. Deployment Architecture

### 19.1 What is configured today (verified from files)

```mermaid
flowchart TB
    U(("Internet users")) --> CF["Cloudflare Quick Tunnel (random trycloudflare URL)"]
    CF -->|"cloudflared LaunchAgent, HTTP to localhost:80"| MAC
    subgraph MAC["macOS host with Docker Desktop"]
        subgraph PROD["compose project hr-portal-prod"]
            C["caddy :80 (Caddyfile.tunnel, HTTP only)"]
            W["web"]
            A["api"]
            WK["worker"]
            B["beat"]
            P[("postgres + pgvector")]
            V[("valkey")]
            M[("minio")]
        end
        BK["backups/ (same disk)"]
    end
    C --> W
    C --> A
    A --> P
    A --> V
    A --> M
    WK --> P
    WK --> V
    WK --> M
    P -.->|"scripts/backup.sh"| BK
    M -.->|"mc mirror"| BK
    WK -->|"SMTP"| SMTP["External SMTP"]
```

- **Intended alternative (not what the local `.env` selects):** a Linux VM with a domain, `Caddyfile` (automatic HTTPS and HSTS) and the same compose file. Documented in `docs/PRODUCTION-DEPLOYMENT.md`, `docs/DEPLOY.md` and the new Oracle guides.
- **Not found:** Terraform or Kubernetes manifests, a CD pipeline, a staging environment, monitoring and alerting, log shipping, off-site backups or a disaster-recovery runbook beyond `docs/BACKUP-RESTORE.md`.

### 19.2 Assessment

| Aspect | State |
|---|---|
| Single point of failure | One host, one Postgres, one worker. Laptop sleep or Docker Desktop restart takes the portal offline. (Inferred from the macOS LaunchAgent target.) |
| TLS | Terminates at Cloudflare. The tunnel leg to Caddy is HTTP on the host. No HSTS in `Caddyfile.tunnel`. |
| URL stability | Quick Tunnel URLs change on restart. `WEB_BASE_URL` and `CORS_ORIGINS` (used in emails and CORS) would have to follow. |
| Migrations | Manual (`make migrate`). |
| Secrets | `.env` on the host, plus the un-ignored dump in `.recovery/` (S-03). |
| Monitoring | None found. `/health` and Docker healthchecks only. |
| Scaling | Vertical only (single API process, one worker, local volumes). |
| Hosting cost claims | The audit documents in `docs/` discuss free tiers. **No free-hosting availability or limit was verified against provider terms in this audit**, and none is asserted here. |

---

## 20. System Data Flow

### 20.1 System architecture

```mermaid
flowchart LR
    BR["Browser"] -->|"HTTPS"| PX["Caddy reverse proxy"]
    PX -->|"/api/v1/*, /health"| API["FastAPI api"]
    PX -->|"all other paths"| WEB["Next.js web"]
    WEB -.->|"SSR, careers pages"| API
    API --> PG[("PostgreSQL")]
    API --> RD[("Valkey")]
    API --> S3[("MinIO / S3")]
    API -.->|"optional"| AV["ClamAV"]
    API -->|"enqueue"| RD
    RD --> WK["Celery worker"]
    WK --> PG
    WK --> S3
    WK --> SMTP["SMTP"]
    BT["Celery beat"] --> RD
    API --> ENG["cv_engine: parser, ATS, matcher, explain (in-process Python package)"]
    WK --> ENG
```

### 20.2 Frontend ↔ backend communication

```mermaid
sequenceDiagram
    participant B as Browser (React, TanStack Query)
    participant P as Caddy or Next rewrite
    participant A as FastAPI
    participant R as Valkey
    participant D as PostgreSQL
    B->>P: GET /api/v1/applications (Bearer access token)
    P->>A: forward
    A->>A: RequestID, CORS, rate limit, headers, feature check
    A->>R: INCR ratelimit:api:ip:minute
    A->>D: user lookup, role, scoped query
    D-->>A: rows
    A-->>B: 200 JSON or error envelope
    Note over B,A: On 401 the client calls POST /auth/refresh once (single-flight), then retries
```

### 20.3 Authentication flow

```mermaid
sequenceDiagram
    participant U as User
    participant W as Web (in-memory access token)
    participant A as API
    participant R as Valkey
    participant D as PostgreSQL
    U->>W: email and password
    W->>A: POST /auth/login
    A->>R: login rate limit by IP
    A->>D: load user, check lock, verify argon2 (dummy hash if unknown)
    alt failure
        A->>D: increment failures, lock after 5 for 15 min
        A-->>W: 401 or account_locked
    else success
        A-->>W: access JWT 15 min, Set-Cookie refresh httpOnly, path /api/v1/auth
    end
    W->>A: API calls with Bearer access token
    A->>D: re-read user and role on every request
    W->>A: POST /auth/refresh (cookie) when access expires or on page reload
    A->>R: check auth:revoked:jti
    A->>A: verify password fingerprint
    A->>R: revoke old jti (rotation)
    A-->>W: new access token and new refresh cookie
    U->>W: logout
    W->>A: POST /auth/logout, jti revoked and cookie cleared
```

### 20.4 CV upload and processing pipeline

```mermaid
flowchart TD
    UP["Upload: public apply, add candidate, add document, draft"] --> VAL["validate_cv: magic bytes, 5 MB, optional ClamAV"]
    VAL -->|"invalid or infected"| REJ["400 / 422 error"]
    VAL --> ST["Document row + ParsedProfile PENDING"]
    ST --> PUT["Write object to MinIO, key org/candidate/doc.ext"]
    PUT --> COM["DB commit"]
    COM -->|"commit fails"| ORPH["orphan_storage_objects, hourly cleanup deletes the object"]
    COM --> ENQ["Celery process_document.delay(document_id)"]
    ENQ -->|"broker down"| FB["reprocess fallback: inline on the API event loop"]
    ENQ --> WRK["Worker"]
    WRK --> TOMB{"candidate in cv:deleted_candidates?"}
    TOMB -->|"yes"| STOP["abort, create nothing"]
    TOMB -->|"no"| EXT["extract_text: pdfplumber, pypdf, OCR if text under 200 chars"]
    EXT --> PAR["RuleBasedParser rule-1.3 (spaCy NER fallback)"]
    PAR --> ATS["ats_check ats-1.0 (A1-A12)"]
    ATS --> FILL["fill empty candidate fields if confidence is at least 0.6"]
    FILL --> SCORE["score every application of the candidate: matcher match-1.0"]
    SCORE --> LOG["ActivityLog, ParsedProfile DONE"]
```

### 20.5 Candidate ↔ job matching pipeline

```mermaid
flowchart LR
    JR["job_requirements: required and preferred skills, experience, education, location, weights_override"] --> M
    PP["parsed_profiles.data: skills, experience years, titles, education, location"] --> M
    CAND["candidate: notice period, location"] --> M
    M["matcher match-1.0: per-component scores, weights renormalized over active components"] --> OUT["MatchResult: overall_score, components, inputs_hash"]
    M --> EX["explain: matched and missing skills, hard flags, advisory disclaimer"]
    OUT --> UI["Recruiter UI: score ring and analysis tab (advisory only)"]
    OUT --> FIN["final-score: match_weight x match + interview_weight x average rating x 20"]
    NOTE["Never auto-rejects or auto-advances"] -.- OUT
```

### 20.6 Background tasks

See the diagram in §12.1.

### 20.7 Production deployment and containers

See the diagrams in §13.3 and §19.1.

---

## 21. Feature Implementation Matrix

Status vocabulary as requested: Fully implemented, Partially implemented, UI only, Backend only, Mock implementation, Not implemented, Unable to verify. "Fully implemented" means present end to end in the source. It does **not** mean tested at runtime for this audit.

| Feature | Frontend | Backend | Database | Status | Evidence |
|---|---|---|---|---|---|
| Login, refresh rotation, logout | `(auth)/login`, `lib/api.ts` | `routers/auth.py`, `services/auth.py` | `users`, Redis | Fully implemented | `tests/test_auth.py`, `e2e/accounts.spec.ts` |
| Forgot / reset / change password | 3 pages | auth routes, Celery email | `users` | Fully implemented | `services/auth.py:210` |
| Forced password change | `/change-password` redirect | `must_change_password` | `users` | Fully implemented | `login/page.tsx` |
| Lockout and rate limiting | Error text | `core/rate_limit.py`, `auth` | Redis | Fully implemented (IP behaviour behind the tunnel unverified) | `core/net.py` |
| RBAC with 5 roles | `lib/permissions.ts` | `core/deps.py` | `users.role` | Fully implemented | `tests/test_rbac.py` |
| Record-level job scoping | Hidden UI | `scope_jobs_query` | `job_team` | Partially implemented | Gaps in search (S-04), bulk (S-09) |
| MFA | – | – | `users.mfa_secret` unused | Not implemented | grep: no reads or writes |
| User management | Settings > Users | `routers/users.py` | `users` | Fully implemented | `test_accounts.py` |
| Organization, logo, departments, locations | Settings pages | `routers/org.py` | `organizations`, `departments`, `locations` | Fully implemented | `test_org_settings.py` |
| Pipeline stages config | Board columns only | seeded by `reference_data` | `pipeline_stages` | Partially implemented | No UI or API to edit stages |
| Job CRUD, publish, close | Jobs pages, job form | `routers/jobs.py` | `jobs`, `job_requirements` | Fully implemented | `test_jobs.py` |
| Job team assignment | – | `PUT /jobs/{id}/team` | `job_team` | Backend only | No FE call |
| Candidate create (manual and CV) | `candidates/new`, `add-candidate-form` | `POST /candidates`, drafts | `candidates`, `documents`, `candidate_drafts` | Fully implemented | `test_add_candidate.py`, `candidate-drafts.spec.ts` |
| Candidate list and detail | `candidates` pages (built from applications) | `/applications` | `applications`, `candidates` | Fully implemented | No standalone candidate list endpoint |
| Candidate compare | `candidates/compare` | `/applications/{id}` | – | Fully implemented | page exists |
| CV upload, validation, storage | dropzones | `cv_validation`, `storage` | `documents`, MinIO | Fully implemented | ClamAV optional and unconfigured |
| CV parse, ATS check | CV tab, analysis | `cv_engine`, Celery | `parsed_profiles`, `ats_checks` | Fully implemented | 695 pure tests pass |
| Parsed-profile correction | analysis UI | `PATCH /parsed-profiles/{id}` | `parsed_profiles` | Fully implemented | |
| Match scoring and explanation | score ring, `match-analysis` | `matcher.py`, `analysis` | `match_results` | Partially implemented | Scores stale after requirement edits (P-12) |
| Semantic or embedding matching (CV-09) | – | – | pgvector extension only | Not implemented | no vector columns |
| Final composite score | `final-score-panel` | `ratings.final_score_panel` | `interview_ratings`, `match_results` | Fully implemented | `test_ratings.py` |
| Interview ratings (1–5) | `interview-ratings.tsx` | `routers/ratings.py` | `interview_ratings` | Fully implemented | |
| Interviews and scorecards (module) | – | `routers/interviews.py` | `interviews`, `scorecards`, `interview_panel` | Backend only | only the flag-off 404 is tested; flag off |
| Offers (module) | – | `routers/offers.py` | `offers`, `documents` | Backend only | only the flag-off 404 is tested; weak checks (S-02) |
| Requisitions (module) | – | `routers/requisitions.py` | `requisitions` | Backend only | only the flag-off 404 is tested; no UI |
| Pipeline board, stage moves | `pipeline-board.tsx` (dnd-kit) | `PATCH /applications/{id}/stage` | `applications`, `activity_logs` | Fully implemented | `hiring-flow.spec.ts` |
| Bulk actions | `bulk-actions-bar.tsx` | `POST /applications/bulk-action` | `applications`, `candidates` | Partially implemented | Access gaps S-09; not atomic |
| Shortlist | card toggle | `POST …/shortlist` | `applications.is_shortlisted` | Fully implemented | |
| Notes with mentions | `notes-panel.tsx` | `candidate_actions` | `notes`, `notifications` | Fully implemented | |
| Notifications | bell, 30 s polling | `routers/comms.py` | `notifications` | Fully implemented | polling, not push |
| Email composer, templates, log | `email-composer.tsx` | `routers/comms.py`, `emails` | `email_templates`, `email_logs` | Partially implemented | No template editor UI; arbitrary recipient (S-10) |
| Stage-triggered email | automatic | `maybe_send_stage_email` | `email_templates.trigger_stage_id` | Fully implemented | best-effort |
| Public careers site | `(public)/careers/*` | `routers/public_jobs.py` | `jobs`, `applications` | Fully implemented (flag off by default) | S-07 |
| Dashboard and analytics | `dashboard`, recharts | `routers/analytics.py` | aggregates | Partially implemented | Interview and offer counts not org-scoped |
| Global search and command palette | `command-palette.tsx` | `GET /search` | `candidates`, `jobs` | Partially implemented | S-04 |
| Saved filters | filters UI | `routers/saved_filters.py` | `saved_filters` | Fully implemented | `test_saved_filters.py` |
| Excel and PDF export | `pdf-export-dialog`, export buttons | `routers/exports.py` | – | Fully implemented | `test_exports.py` |
| Candidate data export (GDPR) | – | `GET /candidates/{id}/export` | – | Backend only | no FE |
| Anonymize | `anonymize-candidate-dialog` | `compliance.anonymize_candidate` | `candidates` | Partially implemented | S-05 |
| Hard delete, bulk delete | delete dialogs | `candidate_delete.py` | cascades | Fully implemented | `test_candidate_delete.py` |
| Retention job | – | Celery beat | `candidates` | Partially implemented | Off by default; S-06 |
| Consent records | apply form checkbox | apply service | `consent_records` | Fully implemented | |
| Audit log | no UI | `GET /audit-logs`, `write_audit` | `audit_logs` | Partially implemented (backend only for viewing; partial write coverage) | S-23 |
| Quick Fill (paste text) | `quick-fill-chatbot`, context | `routers/candidates.py` | – | Fully implemented | `test_quick_parse_api.py`; `quick-fill-card.tsx` is dead |
| Dark mode, responsive UI | `theme-toggle` | – | – | Fully implemented | Responsiveness and accessibility not measured |
| Backup and restore | – | `scripts/*.sh` | – | Partially implemented | gaps in §13.6 |
| Runtime behaviour in Docker | – | – | – | Unable to verify | no Docker access |

---

## 22. Known Issues and Technical Debt

### 22.1 Defects and gaps (verified)

| # | Issue | Where | Impact |
|---|---|---|---|
| T-1 | Stale match scores after job requirement changes. No automatic rescore, and the UI cannot trigger one. | `services/jobs.py`, `routers/jobs.py:103` | Wrong ranking until reprocess |
| T-2 | `spacy.load()` per parse. | `cv_engine/parser.py:551/792` | Slow parsing |
| T-3 | CPU and socket work on the event loop. | `analysis.py`, `candidate_drafts.py`, `clamav.py` | Stalls in a single-process API |
| T-4 | Moving to a HIRED stage by drag-and-drop does not decrement `jobs.openings`. Only the offers module does, and it has no UI. | `applications.apply_stage_change` vs `offers.accept_offer` | Openings never reach zero for most users |
| T-5 | Interview and offer counts on the dashboard are not org or role scoped. A bare `except Exception` could hide an aborted transaction. | `services/analytics.py` | Leaks counts, misleading numbers |
| T-6 | `offers.created_by` and `interviews.created_by` are NOT NULL with `ON DELETE SET NULL`. | models | User deletion would fail |
| T-7 | `Caddyfile.tunnel` comment names `CADDY_CONFIG`, but the variable is `CADDYFILE`. | `Caddyfile.tunnel` | Misleading |
| T-8 | `restore.sh` runs `dropdb` while api/web stay up, and prints a `--profile beat` hint that does not exist. | `scripts/restore.sh` | Restore may fail |
| T-9 | The production validator has an empty `pass` branch for an `http://` `WEB_BASE_URL`. | `core/config.py` | No protection |
| T-10 | Models and migrations diverge for several indexes (GIN trigram). | `models/*`, `alembic/versions` | Autogenerate noise |
| T-11 | The audit viewer's inner join hides system-actor rows (`actor_id=None`). | `compliance.list_audit_logs` | Lost evidence |
| T-12 | The documented "Reprocess" fallback runs parsing inline if the broker is down. | `analysis.reprocess_document` | See P-1 |
| T-13 | Org name is hard-coded in code and defaults. | `config.py`, `server-api.ts`, `brand.tsx` | Branding coupling |

### 22.2 Technical debt (verified)

- **Dead or unused code:** `quick-fill-card.tsx`, `@dnd-kit/sortable`, `lib/cv-autofill.test.mjs` (not run), `users.mfa_secret`, the unused pgvector extension, a duplicate `cv-dropzone`, and 20 backend endpoints with no UI (§8.4).
- **Abandoned experiment:** `apps/web/.cloudflare/` (602 tracked files, 18 MB), `.vinext/`, `dist/` (the last two are ignored), and `.dev.vars`.
- **Lint and format debt:** 15 ruff errors, 6 format diffs, 7 mypy errors, 25 prettier failures (§17.2).
- **Large components and files** (§17.3).
- **Drifted local toolchain:** React 19 and Node 26 locally against React 18 and Node 20 in CI and Docker.
- **Docs ahead of code:** `data-model.md` and `cv-engine.md` describe vector columns, LLM and embedding phases that do not exist.
- **Weak audit coverage** for mutations (S-23) against the project rule.
- **Single-instance design:** the fixed-window limiter, the local volumes and one worker.
- **Working tree not committed:** 8 modified and 8 untracked paths on `feat/api-portal-email-init-admin`, including a new `schemas/email.py` and `tests/test_portal_email.py`. They look related to accepting reserved TLDs such as `.local` for portal emails.

---

## 23. Improvement Roadmap

Proposals only. **No change has been made, and none will be made without your approval.** Effort: S ≈ hours, M ≈ days, L ≈ weeks.

### P0: do first (security and data-safety)

| Item | Why | Effort |
|---|---|---|
| Move `.recovery/` out of the repository (or ignore it); rotate secrets if it was ever shared | S-03 | S |
| Decide on the hosting posture: stop using Quick Tunnel for real HR data, or document the approval | S-22 | S–M |
| Upgrade Next.js to a patched supported release, add `npm audit` to CI, and review the advisories against used features | S-01 | M |
| Apply record-level scope to global search | S-04 | S |
| Fix incomplete anonymize and retention (files, parsed text, `ClientError`, audit visibility) | S-05, S-06 | M |
| Confirm client-IP handling behind the tunnel or proxy, and test the limiters | S-08 | S |

### P1: before wider use

| Item | Why | Effort |
|---|---|---|
| Cache the spaCy model, offload parsing and ClamAV with `to_thread` or Celery, and run uvicorn with more than one worker | P-1 to P-4 | M |
| Add `rescore_job` on requirement changes and a UI trigger | T-1 | S–M |
| Fix the public-apply overwrite and use `client_ip()` | S-07 | S |
| Add a Python lock file (pip-tools or uv), and pip-audit in CI | DEP-2 | S |
| Make CI green: ruff, format, mypy, prettier. Add the Docker build and Playwright to CI. | §17 | M |
| Encrypt and copy backups off-host, and make `backup.sh` fail loudly and fix `restore.sh` | S-21, T-8 | M |
| A separate queue for email with time limits on tasks | P-5 | S |
| Audit-log every mutation, per the project rule | S-23 | M |

### P2: hardening and completeness

| Item | Effort |
|---|---|
| State machines and access checks for offers, requisitions and interviews, plus tests, before enabling them | M–L |
| A web CSP and HSTS on the tunnel config, a body-size limit in Caddy, and a trimmed `/health` response | S |
| Slim production images (multi-stage, no dev extras, pinned tags), resource limits, `no-new-privileges` | M |
| Remove tracked `.cloudflare/` and `.dev.vars`, and delete dead code and unused dependencies | S |
| Bulk actions: one transaction, access checks, fewer queries | M |
| Paginate or virtualize the kanban board | M |
| Bring models and migrations in sync, with a CI drift check | S–M |
| Disable or protect OpenAPI docs in production | S |

### P3: later or optional

| Item | Effort |
|---|---|
| MFA for admins | M |
| Semantic matching (CV-09) with embeddings, only if wanted. Today pgvector is unused. | L |
| UI for the audit log, interviews, offers, requisitions and the template editor | L |
| Monitoring, alerting and structured log shipping | M |
| Component and unit tests for the web app; an accessibility audit | M |
| Revisit multi-tenancy (add `org_id` to `applications`) only if more than one tenant is planned | L |

---

## 24. Final Technical Assessment

### 24.1 Verdict

| Dimension | Assessment |
|---|---|
| Functional completeness (core ATS) | **Strong.** The main recruiting workflow works end to end in source. |
| Architecture | **Good.** Clear layering, a separable CV engine, and consistent error and auth handling. |
| Security (first-party code) | **Reasonable foundations, with gaps**: one data-exposure gap in search, incomplete erasure, weak checks in optional modules, and a secrets-hygiene risk. No confirmed Critical flaw. |
| Dependency security | **Needs work**: Next.js advisories, no Python scanning, no lock file. |
| Operational readiness | **Weak for confidential production use**: a single host, a temporary tunnel, same-host backups, no monitoring, and manual migrations. |
| Performance | **Adequate for a small team**, with identified blocking points. |
| Quality gates | **Not currently green** (ruff, mypy, prettier), and the DB-backed suite was not run here. |
| Maintainability | **Good typing and structure**, but several oversized files and some dead code. |

### 24.2 Metrics

| Metric | Value |
|---|---|
| Tracked files / hand-authored | 1,235 / 492 |
| Tracked directories | 118 (83 excluding build output) |
| API endpoints | 110 (19 routers) |
| DB tables | 32 (12 migrations) |
| Backend runtime / dev Python dependencies | 25 / 8 |
| Frontend runtime / dev dependencies | 23 / 15 (lockfile: 546 packages) |
| Celery tasks | 7 |
| Test functions (API) / E2E specs | 285 / 9 files (7 functional) |

### 24.3 Items that could not be verified

| Item | Why |
|---|---|
| Runtime state of containers, volumes, healthchecks and the tunnel | Docker socket not accessible in the audit sandbox |
| DB-backed pytest suite and Playwright e2e | No Postgres, Redis, MinIO or Docker |
| Live schema vs migrations and models (drift) | No database |
| Python dependency vulnerabilities | `pip-audit` not installed, and installs were not allowed |
| Reachability of each Next.js advisory in this app | Not analysed in depth |
| Client-IP and rate-limit behaviour behind Cloudflare | Needs a running tunnel |
| Contents of `.env` and `.recovery/*` | Deliberately not read (secrets); only key names and non-secret flags were checked |
| Whether `.recovery/*` or `.env` was ever committed or shared | Only the current working tree and `.gitignore` were examined. A full history scan for secrets was not done beyond a pattern grep of tracked files. |
| Parsing accuracy on real CVs | No real CVs. The accuracy scripts were not run. `tests/golden/real/*.pdf` are 1–1.4 KB (likely synthetic), and their contents were not inspected. |
| Frontend bundle size, Lighthouse, WCAG conformance | Build and browser audits were not run |
| ClamAV efficacy | Optional, and unconfigured locally |
| Licence texts of individual dependencies | Only `docs/LICENSES.md` was read |
| Free-hosting limits for any provider | Out of scope, and not verified against provider terms |
| CI outcome on GitHub | Local tool versions differ from CI |
| Whether OpenAPI paths are reachable in production | Inferred from the Caddy routes only |

---

## 25. Glossary of Technologies

| Term | Meaning in this project |
|---|---|
| **ATS** | Applicant Tracking System. The product category, and also the name of the CV "ATS check" that scores a CV's machine-readability. |
| **FastAPI** | Python async web framework used for the API. |
| **Pydantic** | Validation library. Defines request, response and settings models. |
| **SQLAlchemy 2 (async)** | ORM and query builder. |
| **asyncpg / psycopg 3** | PostgreSQL drivers. The API uses asyncpg, and Celery workers use psycopg. |
| **Alembic** | Database migration tool. |
| **Celery** | Background task queue. Uses Valkey as the broker. |
| **Valkey / Redis** | In-memory store for the broker, rate limits and token revocation. Valkey is an open-source Redis fork. |
| **MinIO / S3** | Object storage for CVs. S3 is the API that MinIO speaks. |
| **boto3** | AWS SDK used to talk to S3 or MinIO. |
| **Caddy** | Reverse proxy with automatic HTTPS. |
| **Cloudflare Quick Tunnel** | Temporary public URL that forwards to a local port. |
| **Next.js (App Router)** | React framework. Route groups and `standalone` output are used. |
| **TanStack Query** | Client-side server-state cache. |
| **React Hook Form / Zod** | Form state and schema validation. |
| **shadcn/ui, Radix** | Component pattern and accessible primitives. |
| **Tailwind CSS** | Utility-first CSS. |
| **dnd-kit** | Drag-and-drop library used for the kanban board. |
| **Playwright** | Browser end-to-end test tool. |
| **pdfplumber / pypdf / pypdfium2 / Tesseract** | PDF text extraction, and OCR for scanned CVs. |
| **spaCy (`en_core_web_sm`)** | NLP library. Named-entity recognition for name, organization and location. |
| **scikit-learn (TF-IDF)** | Used only to compare job titles. |
| **pgvector** | PostgreSQL extension for vector similarity. Installed, **not used**. |
| **pg_trgm** | PostgreSQL trigram extension, used for fuzzy search indexes. |
| **Argon2** | Password hashing algorithm. |
| **JWT (HS256)** | Signed tokens for access, refresh and download. |
| **RBAC** | Role-based access control. |
| **Record-level access** | Per-job visibility through `job_team`, enforced by `scope_jobs_query`. |
| **ClamAV / INSTREAM** | Open-source antivirus and the protocol for scanning bytes. |
| **AOF** | Append-only file persistence in Redis and Valkey. |
| **Mailpit** | Local SMTP sink for development. |
| **Ruff / mypy** | Python linter and formatter, and the static type checker. |
| **Mermaid** | Text-based diagram syntax used in this report. |

*End of report.*
