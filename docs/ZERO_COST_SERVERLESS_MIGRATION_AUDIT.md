# JD Portal — Zero-Cost Serverless Migration Feasibility Audit

**Audit type:** Read-only investigation. No application code, schema, Docker Compose, packages, cloud resources or deployments were touched. This file is the only artifact created.
**Audit date:** 2026-12-01
**Branch inspected:** `feat/api-portal-email-init-admin` (working tree incl. uncommitted changes)
**Goal tested:** Run the *complete* JD Portal at ₹0/month, permanently, commercially, with no VPS / Oracle VM / always-on server / Mac mini, on a permanent provider subdomain with HTTPS, public signup + login, role management, persistent PostgreSQL, CV uploads, background processing, GitHub auto-deploy, and no mandatory billing.

**Evidence labels**

| Label | Meaning |
| ----- | ------- |
| **Verified (repo)** | Read directly from this repository |
| **Verified (docs)** | Read from the provider's official pricing/docs/terms on 2026-12-01 (URLs in §17) |
| **Third-party** | Taken from a non-official summary; treat as indicative |
| **Assumption** | My inference; not confirmed by a live deployment or measurement |

FX used for INR figures: **₹90 / USD** (Assumption; same as `docs/PRODUCTION_HOSTING_AUDIT.md`). Taxes excluded.

---

## 0. Verdict (read first)

> **Can the complete JD Portal operate commercially, permanently and reliably at ₹0/month using legitimate free services?**
>
> **No.**

Not the complete portal, and not with all of "commercial", "permanent" and "reliable" true at once.

| Question | Answer | Why (short) |
| -------- | ------ | ----------- |
| Can the **UI** run free, no card, commercially? | **Yes, with work** | Cloudflare Workers Free has no personal-use limit; no card. Needs Next.js 14 → 15 upgrade for OpenNext, or static export of the (already client-rendered) portal. |
| Can a **PostgreSQL DB** be free, no card? | **Yes, but not "reliable"** | Supabase Free pauses after ~1 week of low activity and has **no automatic backups**. Neon Free scales to zero, keeps data, but has only 6 h restore history and 1 GB per project. |
| Can **auth + roles** be free? | **Yes** | Supabase Auth Free (50k MAU, custom JWT claims hook, imports bcrypt/Argon2 hashes). Missing on Free: leaked-password protection, session timeouts, single-session. |
| Can **CV/document storage** be free, no card? | **Yes, small** | Supabase Storage Free: 1 GB, 50 MB/file. Cloudflare R2 (10 GB) **requires a payment method on file**. |
| Can **background jobs** run free? | **Partly** | Cloudflare Queues + Cron + `pg_cron` cover email retries and the 3 housekeeping jobs. They **cannot** run CV parsing. |
| Can **CV parsing** run free on the server? | **No legitimate path** | Needs Python + spaCy + scikit-learn + pdfplumber + Tesseract. Workers Free = **10 ms CPU**; Supabase Edge Functions = **2 s CPU / 256 MB**; Python Workers lack the native packages; GitHub Actions **may not** be used as serverless compute; Render Free says "do not use for production". Only **in-browser** parsing is free and permitted — a second implementation of the CV engine in TypeScript/WASM. |
| Can **OCR** run free on the server? | **No** | Same limits. Only `tesseract.js` in the user's browser. |
| Is **public signup** a migration item? | **It is a new feature** | Today there is no sign-up endpoint by design (admin-created users only). Adding it changes the security model of an HR system and needs a SPEC decision. |
| Is a **permanent provider subdomain** acceptable for business use? | **Doubtful** | Cloudflare says `workers.dev` is for "personal or hobby projects that aren't business-critical". Vercel Hobby and GitHub Pages **prohibit** commercial use. |

**What is technically possible vs. not (one table)**

| Technically possible at ₹0 | Possible but commercially / operationally restricted | Not supported at ₹0 |
| -------------------------- | ---------------------------------------------------- | ------------------- |
| Static/SPA portal UI on Cloudflare Workers/Pages | Hosting on `*.workers.dev` for a business-critical HR tool (Cloudflare advises against) | Server-side CV parsing (spaCy / scikit-learn / pdfplumber) |
| Supabase Postgres + RLS + Auth + Storage (small) | Supabase Free as the system of record for PII (pauses, no backups, no SLA, no support) | Server-side OCR (Tesseract) |
| Email via Brevo (300/day) or Resend (100/day) | Brevo/Resend deliverability without your own domain | ClamAV virus scanning |
| Hourly/daily cleanup via `pg_cron` or Cloudflare Cron | Off-site backups via GitHub Actions (ToS grey zone, PII in GitHub) | Automatic backups / PITR on Supabase Free |
| Queue-based email retries (Cloudflare Queues, 24 h retention) | R2 (needs a payment method; free allowance is generous but bills beyond it) | Redis/Valkey, Celery, Celery Beat, Celery `inspect/revoke` |
| PDF/Excel export generated in the browser | In-browser CV parsing (needs a TS port of the CV engine; conflicts with the repo rule "CV engine stays pure Python") | Per-account lockout equivalent of `max_failed_logins` (no documented Supabase equivalent) |
| Browser-side OCR (`tesseract.js`) for small PDFs | | Org-isolated multi-tenant SaaS signup (not an existing feature) |

**Closest honest recommendation**

1. If **₹0 is a hard cap**: run a **reduced-scope** portal on Cloudflare Workers + Supabase Free + Brevo, accept "best-effort" reliability, no server-side CV parsing, manual backups, and treat it as an internal pilot — **not** a permanent production HR system.
2. If **permanence and reliability matter**: the cheapest *compliant* cloud-native path is about **₹2,700/month** (Supabase Pro + Workers Paid), and the cheapest path overall remains a small always-on host running the existing Docker stack (see `docs/PRODUCTION_HOSTING_AUDIT.md`), which this brief excludes.

---

## 1. Existing architecture inventory

### 1.1 Runtime topology — **Verified (repo)** `docker-compose.prod.yml`, `Caddyfile`

| Service | Image / command | Role | Needs always-on? |
| ------- | --------------- | ---- | ---------------- |
| `caddy` | `caddy:2-alpine` | TLS, routes `/api/v1/*` + `/health` → api, rest → web; sets HSTS/XFO headers | Yes |
| `web` | Next.js 14.2.35 `output: standalone` | UI + SSR for public careers | Yes |
| `api` | `uvicorn app.main:app` (FastAPI) | 109 route handlers | Yes |
| `worker` | `celery … worker --concurrency=1` | CV processing, email, rescoring, cleanup | Yes |
| `beat` | `celery … beat` | 2–3 scheduled jobs | Yes |
| `postgres` | `pgvector/pgvector:pg16` | Primary DB, extensions `vector`, `pg_trgm` | Yes |
| `valkey` | `valkey/valkey:8` | Celery broker/result, rate limits, token revocation, deleted-candidate set | Yes |
| `minio` + `minio-init` | MinIO (AGPL) | CV/document objects | Yes |
| `clamav` (optional profile) | `clamav/clamav:1.4` | Virus scan over TCP | Yes (if enabled) |

### 1.2 Frontend — **Verified (repo)** `apps/web`

24 pages. Rendering mode:

| Group | Pages | Mode |
| ----- | ----- | ---- |
| Auth | `/login`, `/forgot-password`, `/reset-password`, `/change-password` | Client |
| Portal (15) | `/dashboard`; `/candidates`, `/candidates/new`, `/candidates/[id]`, `/candidates/compare`; `/jobs`, `/jobs/new`, `/jobs/[id]`, `/jobs/[id]/edit`; `/settings`, `/settings/account`, `/settings/departments`, `/settings/organization`, `/settings/scoring`, `/settings/users` | **All client components** |
| Public (5) | `/`, `/careers`, `/careers/[slug]`, `/careers/[slug]/apply`, `/careers/[slug]/applied` | **Server components**, `fetch(..., {cache: "no-store"})` to API via `INTERNAL_API_URL`; `generateMetadata` on 3 of them |

Other facts:

- No `route.ts` handlers, no `middleware.ts`, no `next/image`/`next/font` usage found.
- `next.config.mjs` rewrites `/api/v1/*` → API so the refresh cookie is **first-party / same-origin**.
- Access token held in memory; refresh token is an httpOnly cookie (`lib/api.ts`, `credentials: "include"`, shared in-flight refresh because tokens **rotate on use**).
- Stack matches repo rules: Tailwind, shadcn/Radix, TanStack Query, RHF, Zod 4, dnd-kit, recharts.

### 1.3 Backend API — **Verified (repo)** `apps/api/app/routers`

~109 route handlers over 19 routers (1,715 lines routers / 7,685 lines services / 1,218 lines models). Prefix `/api/v1` unless noted.

| Router | Endpoints (method path) |
| ------ | ----------------------- |
| `auth` | POST `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/forgot-password`, `/auth/reset-password`, `/auth/change-password`; GET `/auth/me` |
| `users` | GET `/users`, `/users/lookup`; POST `/users`; PATCH `/users/{id}`, `/users/{id}/role`; POST `/users/{id}/reset-password` |
| `org` | GET `/config`, `/org/settings`; PATCH `/org/settings`; PUT/DELETE `/org/logo`; GET/POST `/departments`; PATCH `/departments/{id}`; GET/POST `/locations`; PATCH `/locations/{id}` |
| `jobs` | GET/POST `/jobs`; GET/PATCH `/jobs/{id}`; GET `/jobs/{id}/board`; POST `/jobs/{id}/publish`, `/close`, `/rescore`; PUT `/jobs/{id}/requirements`, `/team` |
| `applications` | GET `/applications/stages`, `/applications`, `/applications/{id}`, `/{id}/analysis`; POST `/applications/bulk-action`, `/{id}/shortlist`; PATCH `/{id}/stage` |
| `candidates` | POST `/candidates/parse-cv`, `/quick-parse`, `/drafts`, `/drafts/{id}/files`, `/drafts/{id}/commit`, `/bulk-delete`, `/{id}/documents`, `""`; GET `/duplicates`, `/{id}/timeline`, `/{id}/notes`; POST `/{id}/notes`; PATCH/DELETE `/{id}`; DELETE `/drafts/{id}` |
| `documents` | GET `/documents/{id}/download-url`, `/{id}/content`; POST `/{id}/reprocess`; PATCH/DELETE `/{id}` |
| `parsed_profiles` | PATCH `/parsed-profiles/{id}` |
| `comms` | GET/POST `/email-templates`; POST `/emails/preview`, `/emails/send`; GET `/candidates/{id}/emails`; GET `/notifications`; PATCH `/notifications/{id}/read`; POST `/notifications/read-all` |
| `ratings` | GET/POST ratings per application; GET `/applications/{id}/final-score`; PATCH/DELETE `/ratings/{id}`; GET/PUT `/org/scoring-weights` |
| `saved_filters` | GET/POST `/saved-filters`; PUT/DELETE `/saved-filters/{id}` |
| `analytics` | GET `/analytics/overview`, `/funnel`, `/sources`, `/applications-over-time`, `/export`; GET `/search` |
| `exports` | POST `/exports/pdf-summaries`; GET `/exports/excel` |
| `admin` | GET `/candidates/{id}/export`; POST `/candidates/{id}/anonymize` (+ audit router, flag `audit_ui`) |
| `health` | GET `/health` |
| **Flag-gated (off by default)** | `public_jobs` (`/public/jobs`, `/filters`, `/{slug}`, POST `/{slug}/apply`), `interviews`, `offers`, `requisitions` |

Cross-cutting: CORS, `RateLimitMiddleware` (Redis, 300 req/min/IP), `SecurityHeadersMiddleware`, `DisabledFeatureMiddleware`, `RequestIDMiddleware`, uniform error envelope.

### 1.4 Authentication & authorization — **Verified (repo)**

| Aspect | Current implementation |
| ------ | ---------------------- |
| Password hashing | **Argon2** (`argon2-cffi`), min 12 chars, ≥3 of 4 character classes, common-password list, must not contain email local-part |
| Tokens | JWT HS256 (`pyjwt`): access (15 min, claims `sub`, `org`, `role`), refresh (7 d, `jti` + password fingerprint), reset (30 min), download |
| Sessions | Refresh cookie httpOnly, `Secure` forced in production; refresh **rotation**; logout revokes `jti` in **Redis** |
| Brute force | `max_failed_logins=5`, `lockout_minutes=15` per account; login limit 30 / 15 min / IP |
| Forced change | `must_change_password` → 403 `password_change_required` on all non-auth routes |
| Roles | `super_admin`, `hr_admin`, `recruiter`, `hiring_manager`, `interviewer` |
| RBAC | `require_roles(...)` dependencies; `AdminUser` = super_admin + hr_admin |
| Record-level | `job_access_clause`: admins/recruiters org-wide; hiring managers by `Job.hiring_manager_id` or `job_team`; interviewers by `job_team`. Returns **404 not 403** to prevent probing |
| Tenancy | `org_id` on ~17 model columns, **but `ensure_org()` always returns the oldest org** → effectively single-organization |
| **Public signup** | **Does not exist.** `init_admin` docstring: "no public sign-up; every other account is created from Settings > Users" |

### 1.5 PostgreSQL schema — **Verified (repo)** `apps/api/alembic/versions` (12 migrations), `app/models`

Tables (32): `organizations`, `users`, `departments`, `locations`, `pipeline_stages`, `jobs`, `job_requirements`, `job_team`, `candidates`, `applications`, `documents`, `parsed_profiles`, `ats_checks`, `match_results`, `candidate_drafts`, `candidate_draft_files`, `orphan_storage_objects`, `activity_logs`, `audit_logs`, `consent_records`, `notes`, `email_templates`, `email_logs`, `notifications`, `saved_filters`, `interview_ratings`, plus flag-gated `interviews`, `interview_panel`, `scorecard_templates`, `scorecards`, `requisitions`, `offers`.

Postgres-specific features in use:

| Feature | Where | Portability |
| ------- | ----- | ----------- |
| Native `ENUM` types (`user_role`, `job_status`, `application_status`, `document_type`, `virus_scan_status`, `team_role`, `salary_unit`, …) | Migrations 0002, 0007, 0008 | OK on Supabase/Neon |
| `JSONB` (settings, answers, parsed data, metadata, weights) | Many tables | OK |
| `ARRAY` columns (`tags`, skills) with GIN | `candidates`, `parsed_profiles` | OK |
| `pg_trgm` + GIN trigram indexes, `similarity()` | `search.py`, candidate name search | OK (extension available on both) |
| `CREATE EXTENSION vector` | Migration 0001 | **Enabled but unused** (see §1.6) |
| Sequence for application reference numbers | Migration 0003 | OK |
| `asyncpg` + `psycopg` (sync, used by Celery) | `core/db.py` | Needs pooler-compatible config on Supabase/Neon |

### 1.6 pgvector usage — **Verified (repo)**

`rg` across `apps/api` finds `vector` only in `20261120_0001_enable_extensions.py`, a taxonomy entry named "pgvector" in `skills.json`, and `TfidfVectorizer` (scikit-learn) in `matcher.py`. **There is no vector column, no embedding, no ANN index.** Matching is TF-IDF + rules in Python. pgvector is **not a migration blocker**; the extension line can be dropped or kept (both Supabase and Neon offer it).

### 1.7 Celery tasks and schedules — **Verified (repo)** `app/workers`

| Task name | Trigger | Work | Retries | Long-running? |
| --------- | ------- | ---- | ------- | ------------- |
| `process_document` | `.delay()` after upload/reprocess/apply (4 call sites) | Download from MinIO → extract (pdfplumber/pypdf/python-docx) → **OCR fallback** (pypdfium2 render ×2 + Tesseract per page) → rule parser + **spaCy NER** → ATS check → **TF-IDF match** for every application of that candidate → write 3 tables | 5, backoff ≤ 600 s | **Yes (CPU-bound, seconds–tens of seconds for scanned PDFs; unmeasured)** |
| `rescore_job` | `.delay()` on requirement change / `/rescore` | Re-match every application of a job | 3 | Yes (scales with applicants) |
| `send_email` | `.delay()` from auth reset, applications, interviews, emails/send | SMTP send, `timeout=10` | 3, backoff | No |
| `cleanup_orphan_storage` | Beat hourly `:07` | Retry failed MinIO deletes | – | No |
| `cleanup_expired_drafts` | Beat hourly `:22` | Delete 24 h-old drafts + objects | – | No |
| `run_retention_rejected` | Beat daily 03:15 **only if** `retention_rejected_days > 0` | Anonymize rejected candidates | – | Depends on volume |
| `ping` | health | – | – | No |

Celery-dependent control flow: `candidate_delete.revoke_cv_tasks` uses `celery_app.control.inspect()` + `revoke()` to cancel queued CV tasks. `task_acks_late` + `reject_on_worker_lost` give at-least-once semantics.

### 1.8 CV parsing, OCR, document processing — **Verified (repo)** `app/cv_engine`, `app/services/cv_*`

- Pure-Python package (no FastAPI imports) — matches repo rule. ~3,000+ lines (`parser.py` 907, `matcher.py` 307, `ats_check.py` 320, `extract.py` 129, `skills.py` 208, `quick_fill/*`).
- Dependencies with native code: **pdfplumber/pdfminer, pypdf, pypdfium2 (PDFium), python-docx, pytesseract + system `tesseract-ocr`, Pillow, spaCy + `en_core_web_sm`, scikit-learn (numpy/scipy), reportlab, openpyxl**.
- Flow: PDF text < 200 chars → OCR (render at 2× scale, Tesseract per page). spaCy reads first 2,000 / 8,000 chars for name/org entities; failing to load degrades gracefully.
- Upload rules: PDF or DOCX only, **5 MB max**, magic-byte validation, optional ClamAV (skipped when `CLAMAV_HOST` unset).
- Exports: `pdf_summary.py` (reportlab) and `excel_export.py` (openpyxl).
- Repo policy: scores are advisory only; never auto-reject; no name/gender/age/photo/nationality features; no PII in logs.

### 1.9 MinIO operations — **Verified (repo)** `app/core/storage.py` (boto3, path-style S3 v4)

`put_object`, `get_object`, `delete_object`, `list_prefix` (paginator), `delete_all_objects` (demo cleanup), `presigned_download_url` (with `Content-Disposition`). Default `CV_DOWNLOAD_VIA_API=true`: downloads **stream through the API** with authz, keeping the bucket private. Key prefixes include draft areas swept hourly. Only an endpoint URL swap is needed for any S3-compatible store (R2, Supabase Storage S3 endpoint).

### 1.10 SMTP / notifications — **Verified (repo)**

Plain-text SMTP via `smtplib` (host/port/user/password/TLS from env). Email types: application receipt, password reset, temporary-password flows, interview invites, templated candidate emails (`email_templates`, `email_logs`), and in-app `notifications` (DB rows; no push).

### 1.11 Redis/Valkey usage — **Verified (repo)**

Six uses: Celery broker, Celery result backend, global API rate limit, login rate limit (`enforce_rate_limit`), refresh-token revocation (`jti`), "deleted candidate" set so queued CV tasks skip hard-deleted candidates, plus Quick Fill throttling. Fails open on Redis errors (rate limiter) / fails open in worker lookup.

### 1.12 Functions that need long-running or stateful processes

| Function | Why it cannot be a plain short-lived function |
| -------- | -------------------------------------------- |
| CV extract + OCR + spaCy + match | Seconds of CPU, hundreds of MB RAM, native libs |
| `rescore_job` | Loops over N applications |
| Celery retry/backoff/at-least-once | Needs a durable broker + consumer |
| Task revocation | Needs live worker control channel |
| Rate limiting / lockout / revocation | Needs shared fast counter store |
| ClamAV | Daemon with ~1 GB signature DB |
| Excel/PDF export with many rows | CPU heavy for a 10 ms budget |

---

## 2. Complete service replacement map

| Current component | Zero-cost candidate | Free? | Fit | Gap / required rewrite |
| ----------------- | ------------------- | ----- | --- | ---------------------- |
| Caddy (TLS, routing, headers) | Cloudflare edge TLS + `_headers`/Worker headers | Yes | Good | Re-create CSP/HSTS/XFO headers in Worker/`_headers` |
| Next.js `web` (standalone) | Cloudflare Workers (OpenNext) or static export | Yes | Medium | OpenNext supports Next 16 + latest 15 only → **upgrade 14 → 15**; or static export of the 15 client pages + keep SSR only for 5 public pages |
| FastAPI (109 routes) | Next route handlers / Workers + Supabase (PostgREST/RPC/Edge Functions) | Yes | **Poor** | Full rewrite in TS/SQL; Python/FastAPI cannot run on Workers Free (10 ms CPU, Pyodide limits) |
| PostgreSQL 16 + pg_trgm | Supabase Free Postgres (500 MB) or Neon Free (1 GB/project) | Yes (no card) | Medium | Pause (Supabase) / scale-to-zero (Neon); no backups (Supabase Free) |
| pgvector | Not needed | – | – | Drop (unused) |
| Argon2 auth + JWT + Redis revocation | Supabase Auth | Yes | Medium | Hash import supported; lockout, strength rules, `must_change_password` need re-implementation |
| Valkey (rate limit) | Supabase Auth built-in limits + Workers rate limiting binding / Durable Objects (**not verified in this audit**) | Likely | Medium | Per-IP API limiter must be redesigned |
| Celery broker/worker | Cloudflare Queues + queue consumer Worker | Yes (10k ops/day) | Medium for email, **No for CV** | CPU limit blocks CV work |
| Celery Beat | Cloudflare Cron Triggers (5 free) and/or `pg_cron` | Yes | Good | Housekeeping only |
| MinIO | Supabase Storage (1 GB, 50 MB/file) | Yes (no card) | Good for small volume | Re-implement authz via Storage RLS/signed URLs; bucket 1 GB is small |
| MinIO (large) | Cloudflare R2 (10 GB) | Free allowance, **payment method required** | Good | Card/PayPal/wallet on file; usage above free tier is billed |
| SMTP (Mailpit/real) | Brevo (300/day, no card) or Resend (100/day, 3,000/mo) | Yes | Good | Sender-domain verification; daily caps |
| ClamAV | None free/serverless | – | **Gone** | Keep magic-byte validation only |
| CV engine (Python) | Browser-side TS/WASM port | Yes | Poor/Medium | Rewrite + lose spaCy; violates "pure Python engine" repo rule unless the rule is revised |
| OCR (Tesseract) | `tesseract.js` in browser | Yes | Medium | Slow on user device; scanned PDFs only |
| PDF summary (reportlab) / Excel (openpyxl) | `jspdf`/`pdf-lib`, `exceljs` in browser | Yes | Medium | Re-implement layouts |
| Docker Compose / backups scripts | GitHub repo + provider Git integrations | Yes | Good | `scripts/backup.sh` has no free scheduler (see §11) |
| CI (`.github/workflows/ci.yml`) | GitHub Actions | Free on public repos; $12/mo credit on private | Good for CI | CI itself is legitimate use; CI cannot be the production worker |

---

## 3. Provider comparison

All rows **Verified (docs)** unless marked. "Card" = payment method required to use the product.

| Provider / product | Free allowance (relevant) | Card? | Commercial use? | Sleeps / pauses? | DB? | Fit for JD Portal |
| ------------------ | ------------------------- | ----- | --------------- | ---------------- | --- | ----------------- |
| **Cloudflare Workers / Pages Functions (Free)** | 100,000 req/day; **10 ms CPU**; 128 MB; 50 subrequests; 6 connections; 5 Cron Triggers; 64 MiB Worker; static assets 20k files; deploys from Git | No | Yes (no personal-use limit; may not process/collect credit-card data on Free). `workers.dev` = "personal or hobby… not business-critical" | No sleep; **hard stop** at 100k/day (error 1027) | No (use Supabase/Neon via HTTP or Hyperdrive) | **Best free front-end/edge**; unfit for CV compute |
| **Cloudflare Queues (Free)** | 10,000 ops/day (≈3,300 msgs/day at 3 ops each); 24 h retention; 128 KB msg; consumer 15 min wall, 10 ms CPU on Free | No | Yes | No | – | Email retries and cleanup fan-out only |
| **Cloudflare R2** | 10 GB-month, 1 M Class A, 10 M Class B, **free egress** | **Yes** (subscription needs payment method) | Yes | No | – | Good storage; fails "no billing" rule |
| **Supabase Free** | 500 MB DB; 1 GB storage (50 MB/file); 50k MAU; 5 GB egress; 500k Edge invocations; 2 active projects; custom SMTP allowed | No | Allowed ("internal business purposes"); **docs say not recommended for production** | **Paused after ~1 week low activity** (resumable up to 1 year) | Postgres 15+/pgvector/pg_trgm | Best single free backend; reliability gaps |
| **Supabase Edge Functions (Free)** | 2 s CPU, 150 s wall, 256 MB, 20 MB bundle (CLI), 500k invocations | No | Yes | Same project pause | – | Light logic only; not CV/OCR |
| **Neon Free** | 100 projects; 1 GB/project (20 GB total); 100 CU-h/project/mo; scale-to-zero after 5 min (cannot disable); 6 h restore; 5 GB transfer | No | Yes (no white-label resale of Neon) | Compute suspends/resumes; **data stays** | Postgres + pgvector | Better DB durability profile than Supabase Free; no bundled auth/RLS tooling |
| **Firebase Spark** | Hosting 10 GB / 360 MB/day; Firestore 1 GiB; Auth 50k MAU | No | Yes | No | **No PostgreSQL** (Firestore NoSQL; Cloud SQL via SQL Connect = 3-month trial then archived → deleted) | **Disqualified**: no Postgres; Cloud Functions and Cloud Storage "Not applicable" on Spark (need Blaze) |
| **GitHub Pages** | 1 GB site; 100 GB/mo soft bandwidth | No | **No**: not allowed for "online business… or commercial SaaS" | – | – | **Disqualified** (static only + ToS) |
| **Vercel Hobby** | 100 GB transfer, 1 M invocations, 4 CPU-h, 300 s function | No | **No**: "personal or non-commercial use" (ToS updated 2026-10-19). Hobby content may train AI models | – | – | **Disqualified** (also PII + AI-training clause) |
| **Render Free** | 750 h/mo; sleeps after 15 min; ~1 min wake; Postgres **expires after 30 days** (14-day grace then deleted); ephemeral disk | No | Docs: "Do not use them for production applications" | **Yes** | Yes (expiring) | **Disqualified** |
| **Google Cloud Run** | 2 M req, 180k vCPU-s, 360k GiB-s per month; scale-to-zero | **Yes** (billing account required) | Yes | No sleep; cold starts | – | Technically ideal for Python CV container; **fails "no billing"** |
| **GitHub Actions** | Public repos unlimited; private $12/mo credit (~2,000 min) | No | CI yes | – | – | **Cannot be a production worker**: ToS forbids use "as part of a serverless application" and, on GitHub-hosted runners, activity unrelated to building/testing/deploying the repo's software |
| **Brevo (email)** | 300 emails/day, SMTP + API, no card | No | Yes (account approval required; 1,000 queued overflow for transactional) | – | – | Good |
| **Resend (email)** | 100/day, 3,000/mo; no queueing when quota hit (429) | No | Yes | – | – | Acceptable fallback |
| Netlify, Koyeb, Fly.io, Hugging Face Spaces, Deno Deploy, Railway | **Not verified in this audit** | – | – | – | – | Excluded from the recommendation rather than guessed |

Key takeaway: the only providers that are simultaneously **no-card, commercial-permitted and Postgres-capable** are **Supabase Free** and **Neon Free**, with **Cloudflare Workers Free** as the only no-card, commercial-permitted compute — and that compute is capped at **10 ms CPU**.

---

## 4. Recommended final architecture (best-effort ₹0, reduced scope)

```
Browser ──HTTPS──► Cloudflare Workers (Free)  ──► Supabase Auth (JWT, custom claims: org_id, role)
   │               │  Next.js UI (static + few SSR)    Supabase Postgres (RLS, pg_trgm, pg_cron)
   │               │  Thin API: route handlers         Supabase Storage (private bucket, 1 GB)
   │               │  (validation, authz, audit)       Brevo SMTP/API (email, 300/day)
   │               └─► Cloudflare Queues (email retry)
   └── in-browser: pdf.js text extract, tesseract.js OCR, rule-parser (TS), PDF/XLSX export
```

Principles:

1. **Writes go through the Worker**, which holds the Supabase **service-role key** as a Worker secret and re-applies the existing business rules (stage transitions, consent, audit logging). The browser never receives the service key.
2. **RLS is defense in depth** (org + role + job-team scoping) for any direct reads, not the sole authorization layer.
3. **No server-side CV processing.** The browser extracts text/OCR and runs the scoring engine; results are saved as advisory data. Public applicants' parsed output is treated as untrusted input.
4. **Retention/cleanup** in Postgres via `pg_cron` (availability on Free tier believed but **not verified here**) calling SQL functions; Storage object deletion via a small Edge Function or Worker cron.
5. **Neon as the alternative DB**: if Supabase's weekly pause is unacceptable, Neon Free never pauses data, but you then lose bundled Auth/Storage/RLS-with-JWT ergonomics and must pick separate auth (Neon advertises managed Better Auth up to 60k MAU and 5 GB object storage per project on Free — **seen on Neon's plan page, not validated against production behaviour**).

This architecture **does not** provide: server-side CV parsing/OCR, ClamAV, automatic backups, per-account lockout parity, or any SLA.

---

## 5. Database migration strategy

| Step | Detail | Risk |
| ---- | ------ | ---- |
| 1. Target | Supabase Free project (primary) | 500 MB cap; pause policy |
| 2. Extensions | Enable `pg_trgm`; skip `vector` | None |
| 3. Schema | Replay the 12 Alembic revisions against the new DB (`alembic upgrade head`), or `pg_dump --schema-only` + data. Keep Alembic as source of truth (repo rule: all migrations via Alembic) | ENUM + JSONB + GIN all supported |
| 4. Connection mode | Use the **session pooler / Supavisor** string; direct connections are IPv6-only without an add-on. `asyncpg` needs prepared-statement settings disabled for transaction pooling | Medium |
| 5. Data | `pg_dump -Fc` current DB → `pg_restore --no-owner` into Supabase; verify row counts per table | Low |
| 6. Authorization data | Add `profiles` (id → `auth.users.id`, `org_id`, `role`, `must_change_password`, `failed_login_attempts`, `locked_until`) and a **Custom Access Token hook** that injects `org_id` and `role` into the JWT (hook available on Free) | Medium |
| 7. RLS | Enable RLS on **all** tables; policies keyed on `auth.jwt() ->> 'org_id'`, role, and a `job_team` `EXISTS` clause replicating `job_access_clause` | High effort (every table, plus tests) |
| 8. Sizing | 500 MB DB. Assumption: a candidate with parsed profile + ATS + match JSONB ≈ 30–60 KB → **~5–10 k candidates** before the cap. `activity_logs`/`audit_logs` grow unbounded and need pruning | Medium |
| 9. Backup | None automatic on Free — see §11 | **High** |

Rollback: keep the existing Postgres dump; migrations already round-trip in CI (`alembic upgrade head && downgrade base && upgrade head`).

---

## 6. Authentication migration strategy

| Current | Supabase Auth equivalent | Gap |
| ------- | ------------------------ | --- |
| Argon2 hashes | `auth.admin.createUser({ email, password_hash, email_confirm: true })` accepts **bcrypt and Argon2** | None for migration; new passwords become bcrypt |
| Password policy (12 chars, 3 classes, no common, no email-name) | Min length + required characters configurable; common-password check = **leaked-password protection, Pro-only** | Client-side + Worker-side validation must carry the rule |
| `must_change_password` | Store in `profiles`; gate in Worker + RLS | Re-implement |
| Roles (5) | `profiles.role` + JWT claim via hook | OK |
| Access 15 min / refresh 7 d / rotation | Supabase JWT expiry configurable; refresh rotation built in | **Session timeouts and single-session are Pro-only** |
| Account lockout (5 fails / 15 min) | No account-level lockout documented in the sources checked; only per-IP token-bucket limits (bucket 30) | **Gap** — implement in Worker + `profiles` or accept |
| Logout revocation via Redis | `signOut` invalidates refresh tokens server-side | OK |
| Password reset email | Supabase Auth email (needs **custom SMTP**; built-in = 2 emails/hour and only to team members) | Brevo/Resend required |
| Temporary password + admin create | `auth.admin.createUser` + `profiles` row + "must change" flag | Re-implement `/users` endpoints |
| httpOnly refresh cookie, same-origin | Use `@supabase/ssr` cookie sessions on the Worker | Changes the front-end `lib/api.ts` token model |
| **Public signup** | `signUp` exists, but it is **not a current feature** | See below |

**Public signup warning.** The current design intentionally has no self-registration, and `ensure_org()` makes the app single-organization. Opening signup on an HR/ATS means any stranger can obtain an account. Safe variants: invite-only, email-domain allow-list, or admin-approval queue with **zero default privileges**. True multi-organization SaaS signup (self-service org creation with isolated tenants) is a **new product** requiring a SPEC change (project rule: do not invent features).

---

## 7. Background processing strategy

| Job | Free replacement | Survives timeouts? | Notes |
| --- | ---------------- | ------------------ | ----- |
| `send_email` (with retry) | Producer Worker → **Cloudflare Queues** → consumer Worker → Brevo API | Yes — at-least-once, retries ≤ 100, 24 h retention on Free | 3 ops/message → ~3,300 emails/day budget; Brevo cap 300/day is the tighter limit |
| `cleanup_expired_drafts` (hourly) | `pg_cron` SQL + Storage delete via Worker/Edge Function | Yes | Idempotent |
| `cleanup_orphan_storage` (hourly) | Cron-triggered Worker reading `orphan_storage_objects`, calling Storage API | Yes (small batches; 50 subrequests/invocation limit on Free) | Batch ≤ ~40 deletes per run |
| `run_retention_rejected` (daily) | SQL function via `pg_cron` | Yes | Must keep the audit-log write |
| `process_document` | **None server-side** — browser-side pipeline (§8) | n/a | Client closing the tab loses the job unless state is persisted |
| `rescore_job` | Browser-initiated batch (admin's tab) or SQL-based scoring | Weak | If matching moves to SQL/TS, rescoring becomes a set-based query |
| Task revocation | Replace with a `deleted` check in the write path (DB constraint) | Yes | Redis set no longer needed |

GitHub Actions as a scheduled worker is **rejected**: GitHub's Additional Product Terms say Actions "should not be used… as part of a serverless application" and, on GitHub-hosted runners, for activity unrelated to production/testing/deployment of the repository's software.

---

## 8. CV parsing and OCR feasibility

### 8.1 Option matrix

| Option | CPU / memory | Native libs | Legit & free? | Verdict |
| ------ | ------------ | ----------- | ------------- | ------- |
| Python on Cloudflare Workers (Pyodide) | 10 ms CPU Free (30 s default / 5 min max on Paid) | Pure + PyEmscripten wheels only. `pdfplumber` is an **open package request**; scikit-learn has **no upstream PyEmscripten wheel**; spaCy/Tesseract not addressed | Free tier too slow regardless | **No** |
| Supabase Edge Function (Deno) | **2 s CPU**, 256 MB, 20 MB bundle, 150 s wall | None; JS/WASM only | Yes | Text PDFs of 1–3 pages *might* fit with `unpdf`/pdf.js; **OCR and spaCy do not** — **Assumption, unmeasured** |
| Cloudflare Queue consumer | CPU 10 ms Free (configurable to 5 min on Paid) | JS only | – | **No** on Free |
| GitHub Actions workflow dispatch | Generous | Full Linux (Python + Tesseract) | **ToS-prohibited as production compute** | **No** |
| Render Free web service | 512 MB, ~1 min cold start, ephemeral disk | Docker OK | Render: "Do not use for production" | **No** |
| Google Cloud Run (Python container) | Ample | Full | Free allowance exists but **billing account required** | Fails "no billing" |
| **In-browser (pdf.js + `tesseract.js` + TS rule engine)** | User's device | WASM only | Yes, no server cost | **Only workable free path** |

### 8.2 What in-browser parsing costs

- **Port required:** `parser.py` (907 lines), `matcher.py`, `ats_check.py`, `skills.py`, `quick_fill/*` and `skills.json` to TypeScript. The repo rule "The CV engine must stay a pure Python package" would have to be waived or a second engine maintained alongside golden tests (`apps/api/tests/golden`, `tests/cv_engine`).
- **Accuracy loss:** spaCy `en_core_web_sm` NER (name/org extraction) has no equivalent in the TS stack; the parser already degrades gracefully without spaCy, but confidence will drop. **Assumption** — needs a golden-set comparison before accepting.
- **TF-IDF matching:** `TfidfVectorizer` can be re-implemented in TS (small); expect numerical differences vs scikit-learn.
- **OCR:** `tesseract.js` downloads WASM + language data (tens of MB) and typically takes several seconds per page on a laptop (**Assumption**); scanned 5 MB CVs on a low-end device will be slow.
- **Trust model:** parsed text submitted by a client is untrusted. This is acceptable only because scores are **advisory** (repo rule) and never auto-advance/auto-reject. Public applicants (`/careers/.../apply`) parse in their own browser, which is also a privacy gain.
- **Cannot do:** headless/reprocess flows (`/documents/{id}/reprocess` for old files) without a user session; ClamAV scanning.

### 8.3 Verdict

OCR and full-fidelity CV processing **cannot be performed server-side at ₹0 under legitimate terms**. Browser-side processing is **technically possible** but is a rewrite with measurable quality risk.

---

## 9. File storage strategy

| Need | Free option | Limits | Notes |
| ---- | ----------- | ------ | ----- |
| Private CV bucket | **Supabase Storage** | 1 GB total, 50 MB/file, 5 GB cached egress, Basic CDN; no card | At ~0.5 MB average CV (**Assumption**) ≈ 2,000 files; at the 5 MB cap only ~200 |
| Larger bucket | **Cloudflare R2** | 10 GB, 1 M writes, 10 M reads/mo, free egress | **Needs a payment method on file**; overage is billed |
| Access control | Private bucket + Worker-issued short-lived signed URLs, or stream through the Worker (as the API does today with `CV_DOWNLOAD_VIA_API`) | Worker free CPU is fine for streaming; 100 MB request body limit | Keep authz + audit log on every download |
| Uploads | Browser → Worker (validates type/size, magic bytes) → Storage; or signed upload URL | 5 MB limit already enforced by `cv_validation` | Re-implement magic-byte validation in TS |
| Backups of objects | **Not** covered by DB backups (Supabase states Storage objects are excluded) | – | Separate export needed |
| Virus scanning | None available | – | Residual risk; document it |

---

## 10. Permanent URL strategy

| Option | Stable? | HTTPS | Business-appropriate? |
| ------ | ------- | ----- | --------------------- |
| `<name>.workers.dev` (Cloudflare) | Yes as long as the Worker/account exists | Automatic | **Cloudflare: "intended for personal or hobby projects that aren't business-critical"; recommends custom domain/route for production** |
| `<name>.pages.dev` | Yes | Automatic | Not separately verified; Pages shares the Workers free plan |
| `<ref>.supabase.co` | API/DB/Auth only | Yes | Not a UI host; custom domain is a **$10/month add-on**, Vanity URLs Pro-only |
| `<name>.web.app` (Firebase Hosting) | Yes | Yes | Hosting only; no Postgres |
| `<user>.github.io` | Yes | Yes | **Prohibited** for commercial SaaS |
| `<name>.vercel.app` | Yes | Yes | **Prohibited** for commercial use on Hobby |
| `<name>.onrender.com` | Yes | Yes | Not for production |
| Own domain | – | – | Registration is **not free** (Assumption: ~₹700–1,200/year). A free subdomain you do not control cannot host verified sender records for Brevo/Resend, so password-reset deliverability suffers without a domain |

Honest conclusion: a *permanent, business-appropriate* URL **plus** deliverable email effectively needs an owned domain. The strict "provider subdomain only" requirement is achievable technically but is explicitly discouraged by the provider for business-critical use.

---

## 11. Security assessment

| Area | Current (repo) | Target (reduced architecture) | Assessment |
| ---- | -------------- | ----------------------------- | ---------- |
| **Password hashing** | Argon2 | Supabase bcrypt (imports Argon2) | Acceptable; slight downgrade for *new* passwords |
| **Auth & sessions** | JWT + rotating refresh + Redis revocation | Supabase Auth JWT + rotation | Equivalent; session timeouts/single-session unavailable on Free |
| **Brute-force** | Per-account lockout + per-IP limit | Per-IP token buckets only (Supabase) | **Regression** unless rebuilt in Worker + DB |
| **RBAC** | `require_roles` dependencies | Worker checks + RLS policies | Achievable; must be tested exhaustively |
| **Record-level access** | `job_access_clause`, 404 not 403 | RLS `EXISTS` on `job_team` + same 404 semantics in Worker | High effort, high value |
| **Row Level Security** | **Not used today** (authz in app) | Mandatory on every table | New work: every table, every role, plus pgTAP-style tests |
| **Org isolation** | Single org in practice; `org_id` columns exist | RLS by `org_id` claim | Design is ready only for single-org; multi-tenant needs product work |
| **File access / CV privacy** | Private MinIO, API-mediated download, signed URLs optional | Private bucket + Worker mediation | Equivalent if you keep mediation; direct public buckets must be avoided |
| **API rate limiting** | Redis fixed-window (300/min/IP) | Workers rate-limiting/Durable Objects (**not verified here**), Supabase Auth limits | Needs design; Cloudflare WAF rules need a zone you control |
| **Secrets** | `.env`, production validators (JWT ≥ 32 chars, no placeholders) | Worker secrets (encrypted), Supabase dashboard secrets, GitHub secrets | Fine; `service_role` key must exist **only** in the Worker |
| **Backups / restore** | `scripts/backup.sh` + `restore.sh` (pg_dump + MinIO mirror) | **Supabase Free: no automatic backups, no PITR**; Neon Free: 6 h instant restore + 1 manual snapshot | **Critical gap.** Only options: manual `supabase db dump`, or scheduled GitHub Action dump of the project's own DB (grey area under Actions ToS; would place PII in GitHub artifacts → must be encrypted). A laptop cron violates "no Mac dependency" |
| **PII / consent / audit** | `consent_records`, `audit_logs`, no PII in logs | Must be preserved in Worker/SQL | Free tiers: log retention 1 day (Supabase), community support, **no SLA/DPA assurances assumed** — confirm with counsel (Assumption) |
| **Data residency** | Self-chosen | Provider regions | Not assessed; relevant for Indian DPDP obligations (Assumption — legal review) |
| **Provider terms** | n/a | Supabase ToS: "internal business purposes"; Free "not recommended for production" | Documented risk |
| **Virus scanning** | Optional ClamAV | None | Gap |
| **Edge CPU for crypto** | Argon2 in Python | Hashing offloaded to Supabase Auth | Required — Workers Free cannot hash in 10 ms |

---

## 12. Monthly cost estimate

| Scenario | Components | Monthly (USD) | Monthly (₹ @ 90) | Card? |
| -------- | ---------- | ------------- | ---------------- | ----- |
| **A. Strict ₹0 (reduced scope)** | Workers Free, Supabase Free, Brevo Free, GitHub free | $0 | **₹0** | No |
| A + R2 (more files) | + R2 within free tier | $0 while ≤ 10 GB / 1 M writes / 10 M reads, else usage-billed | ₹0 → small | **Yes** (payment method) |
| **B. Compliant "production-grade" cloud** | Supabase **Pro** $25 (includes $10 compute credit; 8 GB DB, daily backups 7 d, no pause, spend cap on by default) + Workers **Paid** $5 + Brevo Free | ≈ $30 | **≈ ₹2,700** | Yes |
| B + CV compute | + a paid always-on/serverless Python host | ≥ $5–10 (Assumption) | ≈ ₹450–900+ | Yes |
| C. Existing stack on a small VPS (excluded by brief) | See `docs/PRODUCTION_HOSTING_AUDIT.md` (₹400–900 typical, Assumption) | – | ₹400–900 | Yes |
| Domain (any scenario wanting reliable email) | Registration | ≈ $8–13/yr (Assumption) | ≈ ₹60–100/mo | Yes |

Unexpected-charge risk:

- **Cloudflare Workers Free**: no overage; excess is rejected (error 1027), not billed.
- **Supabase Free**: not billed; quota excess can restrict projects (402 responses) after a grace period.
- **R2**: bills beyond free tier once the subscription exists.
- **Supabase Pro**: spend cap default on; turning it off enables pay-as-you-grow.
- **Firebase Blaze / Cloud Run**: usage billed above allowance.

---

## 13. Free-tier restrictions that matter

| Provider | Restriction | Impact |
| -------- | ----------- | ------ |
| Cloudflare Workers Free | **10 ms CPU/request**, 100k req/day, 128 MB, 50 subrequests, 6 concurrent outbound connections | No heavy compute; careers pages can exhaust the daily budget (scraping/DoS = outage) |
| Cloudflare Cron Free | 5 triggers per account, 10 ms CPU | Housekeeping only |
| Cloudflare Queues Free | 10k ops/day, 24 h retention | Email fan-out only |
| R2 | Payment method required | Violates "no billing" |
| Supabase Free | Pause after ~1 week low activity; 2 active projects; 500 MB DB; 1 GB storage; 50 MB file; **no automatic backups**; 1-day logs; no Pro-only auth hardening; no vanity/custom domain | Production risk |
| Supabase Auth email | Built-in provider: **2 emails/hour**, team-only recipients; custom SMTP default 30/hour (adjustable) | Reset emails require Brevo/Resend |
| Supabase Edge Functions | 2 s CPU, 256 MB, 150 s wall, 20 MB bundle | No CV/OCR |
| Neon Free | 1 GB/project; 100 CU-h; scale-to-zero; 6 h restore | Small and no deep recovery |
| Brevo Free | 300/day; transactional overflow queue 1,000 then dropped; approval required | Notification ceiling |
| Resend Free | 100/day, 3,000/mo; **no retry/queue** at quota | Notification ceiling |
| GitHub Actions | Free minutes only for CI; production-compute use prohibited | Cannot host workers |
| Vercel Hobby / GitHub Pages | Commercial use prohibited | Unusable |
| Render Free | Sleep, expiring DB, "not for production" | Unusable |

---

## 14. Migration complexity

Scale: Low / Medium / High / Very high. Person-week estimates are **Assumptions** for one experienced full-stack developer.

| Workstream | Complexity | Estimate | Notes |
| ---------- | ---------- | -------- | ----- |
| Front-end: Next 14 → 15 + OpenNext/Cloudflare **or** static export of 15 client pages | Medium | 1–3 wk | React 19/Next 15 breaking changes; replace `rewrites` and SSR fetches; rework `[id]`/`[slug]` pages if static-exported |
| DB move + Alembic replay + pooler tuning | Low–Medium | 1 wk | Straight Postgres |
| Auth migration (Supabase, hash import, claims hook, profiles) | Medium–High | 2–3 wk | Lockout/force-change parity |
| **RLS for ~32 tables + record-level job access + tests** | **High** | 3–4 wk | Largest security surface |
| **API rewrite: 109 endpoints, 19 routers, ~7.7k lines of services, 5 roles, audit logging, consent, bulk actions, exports, search/trigram, analytics, offers/interviews/requisitions** | **Very high** | 10–14 wk | FastAPI/Pydantic/SQLAlchemy cannot run on Workers Free; it becomes TypeScript + SQL/RPC |
| CV engine port to TS + OCR in browser + golden-set parity | **Very high** | 4–6 wk | Quality risk; violates current repo rule |
| Background jobs (Queues/Cron/pg_cron) | Medium | 1–2 wk | Straightforward for non-CV jobs |
| Storage + signed/mediated downloads + draft lifecycle | Medium | 1–2 wk | Re-implement draft sweep |
| Email provider + templates + deliverability (domain, DKIM) | Low–Medium | 1 wk | Needs owned domain for good deliverability |
| Test rewrite: pytest suite (~25 modules + golden CV tests) → TS/Vitest + Playwright | **High** | 3–5 wk | Playwright e2e partly reusable |
| Backup/restore tooling | Medium | 1 wk | Constrained by the no-server rule |
| **Total** | **Very high** | **≈ 28–42 person-weeks (Assumption)** | This is effectively a rewrite, not a migration |

---

## 15. Features that cannot be preserved at ₹0

| # | Feature | Status | Reason |
| - | ------- | ------ | ------ |
| 1 | Server-side CV parsing/scoring pipeline (`process_document`) | **Cannot be preserved** | No legitimate free server compute for spaCy/scikit-learn/pdfplumber |
| 2 | Server-side OCR fallback | **Cannot be preserved** | Same; browser-only substitute |
| 3 | ClamAV virus scanning | **Lost** | No free daemon host |
| 4 | Celery task revocation, result backend, at-least-once guarantees for CV jobs | **Lost** | No Celery/Redis; Queues only for email |
| 5 | Redis-backed global API rate limit | **Redesign** | No Valkey |
| 6 | Per-account lockout (5 fails / 15 min) | **At risk** | No documented Supabase equivalent; must be rebuilt |
| 7 | Automatic backups / PITR | **Lost on Supabase Free** | Pro feature |
| 8 | Reprocess existing documents server-side (`/documents/{id}/reprocess`) | **Lost / changes to client-initiated** | No server compute |
| 9 | Bulk rescore of large jobs | **Degraded** | Needs client or SQL-based approach |
| 10 | Always-on 24/7 reliability | **Not guaranteed** | Supabase Free pause; no SLA; Worker 100k/day cap |
| 11 | pgvector embeddings | n/a | Unused today |
| 12 | Pure-Python CV engine package rule | **Conflict** | Browser port needed |
| 13 | Public signup | **Not a current feature** | Requires product/SPEC decision |
| 14 | Multi-organization isolation | **Not a current feature** | `ensure_org()` is single-tenant today |
| 15 | Large CV archives | **Constrained** | 1 GB (Supabase) unless R2 with payment method |

---

## 16. Step-by-step implementation plan (if the reduced architecture is chosen)

**Phase 0 — Decisions (before any code)**
1. Decide that *cut* features (§15) are acceptable, or accept ~₹2,700/month (Scenario B).
2. Decide signup policy (invite-only / allow-list / approval) and record it in `docs/SPEC.md`; single-org vs multi-org.
3. Decide whether the repo rule "CV engine stays pure Python" is amended.
4. Decide on an owned domain (needed for Brevo/Resend DKIM and a non-`workers.dev` production URL).

**Phase 1 — Prove the riskiest assumptions (spikes, ≤ 1 week each)**
5. Measure real `process_document` time/CPU/RAM on a sample of the golden CVs (never measured in this audit).
6. Prototype pdf.js + `tesseract.js` + a TS port of 2 parser functions; compare against golden fixtures for accuracy.
7. Prove Supabase Auth hash import + custom-claims hook + RLS on three tables (`jobs`, `applications`, `documents`).
8. Prove Cloudflare Worker + Supabase REST latency and the 50-subrequest limit on the heaviest endpoint (`/applications` list, `/jobs/{id}/board`).
9. Prove Next 15 + OpenNext deploy on Workers Free (bundle/startup/CPU), or static-export feasibility.

**Phase 2 — Foundation**
10. Create Supabase project; apply Alembic schema; enable `pg_trgm`; configure pooler and custom SMTP (Brevo).
11. Implement `profiles` + Custom Access Token hook; import users (Argon2 hashes); migrate roles.
12. Implement RLS for every table + automated policy tests per role; add org + job-team scoping.
13. Configure Cloudflare Workers project with Git-based auto deploy from GitHub; set Worker secrets (service role key, Brevo key).

**Phase 3 — Application port (feature slices, each with tests)**
14. Auth slice: login/refresh/logout/forgot/reset/change-password, `must_change_password`, lockout.
15. Users/org/departments/locations/scoring weights.
16. Jobs, requirements, team, publish/close.
17. Candidates, drafts, documents (Storage), duplicates, notes, timeline, delete/anonymize/export.
18. Applications, stages, bulk actions, ratings, final score, saved filters, search, analytics.
19. Comms: templates, preview/send, notifications, email logs via Queues.
20. CV pipeline (browser): extract → OCR → parse → ATS → match → save as advisory; honour consent and "no protected attributes" rules.
21. Exports (PDF/Excel) in browser; audit entries for each export.
22. Optional modules behind flags: public careers/apply, interviews, offers, requisitions.

**Phase 4 — Operations**
23. `pg_cron`/Cron Triggers for drafts, orphan storage, retention.
24. Backup procedure: documented `supabase db dump` + storage export; if automated via GitHub Actions, encrypt output and legal-review the ToS grey area.
25. Keep-alive is *not* a hack: real traffic or a dashboard login within each week prevents pause; document it and alert on the Supabase pause-warning email.
26. Monitoring: Cloudflare analytics for daily-request burn; alert at 70% of 100k.

**Phase 5 — Cutover**
27. Parallel run on staging; run Playwright flows (login, add candidate, apply, stage move, export).
28. Freeze old stack; final data dump → restore; verify counts; switch DNS/URL.
29. Keep old dump and Docker stack read-only for 30 days (do **not** delete existing infrastructure until sign-off).

---

## 17. Sources (checked 2026-12-01)

Official:
- Supabase pricing — https://supabase.com/pricing
- Supabase project pausing — https://supabase.com/docs/guides/platform/free-project-pausing
- Supabase production checklist — https://supabase.com/docs/guides/deployment/going-into-prod
- Supabase backups — https://supabase.com/docs/guides/platform/backups ; Free-plan backups FAQ — https://supabase.com/kb/faqs/platform/free-plan-backups
- Supabase Edge Function limits — https://supabase.com/docs/guides/functions/limits
- Supabase custom SMTP / rate limits — https://supabase.com/docs/guides/auth/auth-smtp , https://supabase.com/docs/guides/auth/rate-limits
- Supabase hash import (Auth0 migration guide) — https://supabase.com/kb/guides/migrate-from-auth0
- Supabase Terms — https://supabase.com/terms
- Cloudflare Workers limits — https://developers.cloudflare.com/workers/platform/limits/
- Cloudflare Workers pricing — https://developers.cloudflare.com/workers/platform/pricing/
- Cloudflare Queues pricing/limits — https://developers.cloudflare.com/queues/platform/pricing/ , https://developers.cloudflare.com/queues/platform/limits/
- Cloudflare R2 pricing / get started — https://developers.cloudflare.com/r2/pricing/ , https://developers.cloudflare.com/r2/get-started/
- Cloudflare billing profile — https://developers.cloudflare.com/billing/get-started/create-billing-profile/
- Cloudflare Python packages — https://developers.cloudflare.com/workers/languages/python/packages/
- OpenNext Cloudflare — https://opennext.js.org/cloudflare
- Firebase pricing — https://firebase.google.com/pricing
- Vercel Terms (updated 2026-10-19) — https://vercel.com/legal/terms ; Hobby plan — https://vercel.com/docs/plans/hobby ; Fair use — https://vercel.com/docs/limits/fair-use-guidelines
- GitHub Additional Product Terms (Pages, Actions) — https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features ; Pages limits — https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits ; Actions billing — https://docs.github.com/en/billing/reference/product-usage-included
- Render free tier — https://render.com/docs/free
- Neon plans / free limits / terms — https://neon.com/docs/introduction/plans , https://neon.com/faqs/free-plan-limits-and-quotas
- Google Cloud Run pricing, Free Tier — https://cloud.google.com/run/pricing , https://docs.cloud.google.com/free/docs/free-cloud-features
- Brevo free plan FAQ — https://help.brevo.com/hc/en-us/articles/208580669-FAQs-What-are-the-limits-of-the-Free-plan
- Resend pricing/limits — https://resend.com/pricing , https://resend.com/docs/knowledge-base/account-quotas-and-limits

Third-party / community (indicative only): convika.com Cloudflare Workers free-plan summary (commercial-use reading), snapdeploy.dev "State of Free Hosting 2026".

**Not verified in this audit (called out where relevant):** Cloudflare Workers rate-limiting binding and Durable Objects free-tier availability; `pg_cron` availability on Supabase Free; Cloudflare `pages.dev` business-use wording; Netlify, Koyeb, Fly.io, Hugging Face Spaces, Deno Deploy, Railway; actual CV processing time/memory on this codebase; real data-volume per candidate.

---

## 18. Final verdict (restated)

**The complete JD Portal cannot operate commercially, permanently and reliably at ₹0/month using legitimate free services.**

- **Technically possible at ₹0 (no card):** UI hosting, Postgres, auth, roles, small private file storage, transactional email within daily caps, queue-based email retries, scheduled housekeeping — as a **rewrite** of the API and an in-browser CV engine.
- **Possible only with a payment method:** Cloudflare R2, Google Cloud Run (the only clean serverless home for the existing Python CV engine).
- **Commercially restricted or discouraged:** Vercel Hobby, GitHub Pages (prohibited); `workers.dev` for business-critical use (discouraged); Supabase Free for production PII (allowed by terms, but pauses, no backups, no SLA); Render Free (not for production); GitHub Actions as a worker (prohibited).
- **Unsupported at ₹0:** server-side CV parsing and OCR, ClamAV, Celery/Valkey semantics, automatic backups, guaranteed uptime.

If the hard requirement is **"complete feature set"**, the cost floor is a small paid compute or the existing Docker stack on an always-on host. If the hard requirement is **"₹0"**, the portal must accept a reduced, best-effort, rewritten scope suitable for a pilot rather than a permanent commercial HR system of record.
