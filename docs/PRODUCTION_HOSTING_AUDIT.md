# Production Hosting & Permanent Deployment Feasibility Audit

**Project:** JD Portal (Internal HR Hiring / ATS)  
**Audit type:** Read-only feasibility investigation (no code, Compose, or cloud changes)  
**Audit date:** 2026-12-01  
**Scope:** Permanent public URL, HTTPS, 24/7 availability, data persistence, crash recovery, minimum cost (prefer ₹0/month), no mandatory payment method if a genuine free option exists.

**Evidence classes used in this document**

| Label | Meaning |
| ----- | ------- |
| **Verified (repo)** | Observed in this repository’s configs / code / docs |
| **Verified (docs)** | Taken from the provider’s official docs/pricing pages as of audit date |
| **Assumption** | Reasonable inference; not confirmed by a live deploy in this audit |

FX note for INR estimates: approx. **₹90 / USD** and **₹95 / EUR** (Assumption; verify live rates before budgeting). GST/VAT not always included.

---

## Verdict (read this first)

### Can this exact JD Portal architecture run permanently at ₹0/month?

**No — not while meeting all stated production requirements at once.**

The exact stack (`docker-compose.prod.yml`: Caddy + Next.js standalone + FastAPI/uvicorn + Celery worker + Celery beat + PostgreSQL 16/pgvector + Valkey + MinIO) needs **multiple always-on processes**, **persistent disks**, and **stable public HTTPS**. Free PaaS tiers that require **no payment method** either:

- sleep / scale-to-zero (breaking 24/7 and Celery),
- expire databases,
- cannot host long-running workers,
- or cannot host this multi-container architecture without a rewrite.

### Closest ₹0 compute path (with caveats)

| Option | Fits exact architecture? | Truly ₹0 forever? | Payment method | Blocks permanent public production? |
| ------ | ------------------------ | ----------------- | -------------- | ----------------------------------- |
| **Oracle Cloud Always Free** (Ampere A1 ~2 OCPU / 12 GB) | **Yes** (single VM + Docker Compose) | **Yes for Always Free-eligible resources** if you stay inside quotas | **Usually required** for identity verification (card not charged unless you upgrade / leave Always Free) — Verified (docs: Oracle Free Tier FAQ) | Capacity errors; idle-instance reclamation; account idle rules; ARM images |
| **Mac Mini you already own + Docker** | Yes | Hardware sunk cost; electricity not ₹0 | N/A | **Depends on Mac power/sleep**; Quick Tunnel URLs are temporary (**disallowed** for permanent hosting) |
| **Mac Mini + Cloudflare Named Tunnel** | Yes | Tunnel free; **domain usually costs money** | Cloudflare free account OK | Violates “no Mac dependency”; domain renewal cost |

### Minimum-cost reliable architecture (recommended)

1. **Preferred if Always Free capacity works:** Oracle Always Free VM running `docker-compose.prod.yml` unchanged + permanent hostname (OCI public IP + free subdomain or purchased domain) + off-box backups.  
2. **If Oracle is unavailable / unstable:** One small always-on VPS (**~₹400–900/month** typical for 2–4 GB RAM class; verify current quotes) running the same Compose stack.  
3. **Do not use** Render/Railway Free, Neon Free alone, Supabase Free alone, Firebase Hosting, or Cloudflare Workers as the sole home for this exact architecture if you need 24/7 + Celery + durable files.

**What must be paid (or already owned) for reliable public production**

| Component | Can it be free permanently? | Notes |
| --------- | --------------------------- | ----- |
| Always-on compute for API + web + worker + beat | Rarely without card / hardware you own | Main cost driver |
| Postgres + volumes | Self-hosted on free VM yes; managed free tiers sleep/pause | Neon/Supabase free ≠ 24/7 always-warm |
| Object storage | Cloudflare R2 free tier possible (10 GB) | S3-compatible; env-only swap — Verified (repo + R2 docs) |
| Valkey/Redis for Celery | Self-host on VM; managed free Redis burns Celery poll quota | Upstash Free unsuitable for idle Celery |
| Permanent hostname | Provider subdomain sometimes free; custom domain usually ₹300–1,200+/year | Named Tunnel needs a domain on Cloudflare |
| SMTP | Free tiers exist with limits | Already documented in repo |

---

## 1. Existing architecture

### 1.1 Frontend — Verified (repo)

| Item | Value |
| ---- | ----- |
| Framework | Next.js **14.2.35** (App Router) + React 18 + TypeScript |
| UI stack | Tailwind, shadcn/Radix, TanStack Query, React Hook Form, Zod |
| Node | `>=20` (`apps/web/package.json`) |
| Build | `npm run build` (Docker multi-stage `deps` → `build` → `prod`) |
| Prod start | `node server.js` from Next **standalone** output (`apps/web/Dockerfile`) |
| Public API URL | `NEXT_PUBLIC_API_URL` empty in prod → browser calls same origin `/api/v1` |
| Dev proxy | `next.config.mjs` rewrites `/api/v1/*` and `/health` to `INTERNAL_API_URL` |
| Prod routing | Caddy proxies `/api/v1/*` and `/health` to `api:8000`; everything else to `web:3000` |

**Implication:** Frontend is **not** a static export. It needs a **persistent Node process** (or an equivalent SSR host). Cloudflare Pages static export / Firebase Hosting alone are a poor fit without application changes (out of scope for this audit).

### 1.2 Backend — Verified (repo)

| Item | Value |
| ---- | ----- |
| Framework | FastAPI (`fastapi>=0.115,<1.0`) + Pydantic v2 |
| Runtime | Python **3.11** (`apps/api/Dockerfile`, `requires-python >=3.11,<3.13`) |
| ASGI server | **uvicorn** |
| Dev start | `uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload` |
| Prod start | `uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips "*"` |
| Heavy deps | spaCy model `en_core_web_sm`, Tesseract OCR, scikit-learn, pdf/docx parsers |

**Implication:** Backend requires a **long-lived process**, significant image size/RAM (CV engine), and is not a natural Cloudflare Worker / Firebase Function target without a major rewrite.

### 1.3 PostgreSQL + pgvector — Verified (repo)

| Item | Value |
| ---- | ----- |
| Image | `pgvector/pgvector:pg16` |
| Extensions (migration `0001`) | `vector`, `pg_trgm` |
| Persistence | Docker volume `postgres_data` |
| Prod exposure | Not published on host (Compose internal only) |

**Note:** Matching currently uses sklearn TF-IDF in application code; `vector` is still **required by Alembic** at migrate time. Managed Postgres must allow `CREATE EXTENSION vector`.

### 1.4 Valkey / Redis — Verified (repo)

| Item | Value |
| ---- | ----- |
| Image | `valkey/valkey:8-alpine` (Redis-protocol compatible) |
| Persistence | AOF (`--appendonly yes`) + volume `valkey_data` / `redis_data` |
| Usage | Rate limits, refresh-token revocation, Celery broker DB1, result backend DB2 |

### 1.5 Celery workers and schedules — Verified (repo)

| Service | Command / role |
| ------- | -------------- |
| `worker` | `celery -A app.workers.celery_app worker` (prod concurrency **1**) |
| `beat` | `celery -A app.workers.celery_app beat` with schedule in `/tmp` |
| Hourly | `cleanup_orphan_storage` (minute 7), `cleanup_expired_drafts` (minute 22) |
| Optional daily | `run_retention_rejected` if `RETENTION_REJECTED_DAYS > 0` |
| Async work | CV processing / document tasks (`app.workers.tasks`) |

**Implication:** Celery **must** run continuously. Serverless platforms and free Redis-with-command-caps (e.g. Upstash Free) are poor fits because idle workers poll the broker.

### 1.6 MinIO / object storage — Verified (repo)

| Item | Value |
| ---- | ----- |
| Image | `cgr.dev/chainguard/minio:latest` |
| API | S3 via **boto3**, path-style addressing (`apps/api/app/core/storage.py`) |
| Bucket | `S3_BUCKET` (default `cvs`), created by `minio-init` |
| Prod ports | Not published; recommended `CV_DOWNLOAD_VIA_API=true` |
| Persistence | Volume `minio_data` |

**Can MinIO be replaced without application code changes?**  
**Yes (env-only)** for any S3-compatible store that supports path-style signed requests: set `S3_ENDPOINT_URL`, keys, bucket, region. Cloudflare R2 / AWS S3 / many others are candidates. Presigned browser downloads additionally need a reachable `S3_PUBLIC_ENDPOINT_URL` if `CV_DOWNLOAD_VIA_API=false`.

### 1.7 Caddy / reverse proxy — Verified (repo)

| File | Role |
| ---- | ---- |
| `Caddyfile` | HTTPS via Let’s Encrypt for `{$DOMAIN}`; HSTS; routes API + web |
| `Caddyfile.tunnel` | HTTP `:80` only for temporary Cloudflare Quick Tunnel testing |
| Compose | Only Caddy publishes host `80`/`443` in prod |

### 1.8 Docker artifacts — Verified (repo)

| File | Purpose |
| ---- | ------- |
| `docker-compose.yml` | Dev stack (hot reload, Mailpit, published DB/Redis/MinIO ports) |
| `docker-compose.prod.yml` | Production: `restart: unless-stopped`, healthchecks, Caddy edge |
| `docker-compose.e2e.yml` | Isolated Playwright stack |
| `apps/api/Dockerfile` | Python 3.11-slim + OCR/spaCy |
| `apps/web/Dockerfile` | Node 20 Alpine multi-stage standalone |

### 1.9 Environment variables and secrets — Verified (repo)

Documented in `.env.example` and `.env.production.example` (do not commit real `.env`):

- **Identity / crypto:** `JWT_SECRET` (≥32 chars in production), token TTLs  
- **DB:** `POSTGRES_*` / `DATABASE_URL`  
- **Broker:** `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`  
- **Storage:** `MINIO_*` / `S3_*`, `CV_DOWNLOAD_VIA_API`  
- **Edge / cookies:** `DOMAIN`, `CORS_ORIGINS`, `WEB_BASE_URL`, `COOKIE_SECURE`, `TRUST_PROXY_HEADERS`  
- **Email:** `SMTP_*`  
- **Optional:** ClamAV, module flags, `BACKUP_ENCRYPTION_KEY`, retention  

Secrets generation: `scripts/generate-secrets.sh`.

### 1.10 Auth and frontend ↔ backend communication — Verified (repo)

- Login issues access token + **HttpOnly refresh cookie** (`refresh_token`, path `/api/v1/auth`).  
- Production forces Secure cookies when `APP_ENV=production`.  
- Browser uses **same-origin** `/api/v1/...` so the refresh cookie stays first-party.  
- Splitting frontend and API across different sites without a shared reverse proxy requires CORS + cookie redesign (not free of risk; treated as a **deployment blocker** for naive split hosting).

---

## 2. Current deployment structure

### 2.1 Intended production topology — Verified (repo docs)

Documented primarily in `docs/PRODUCTION-DEPLOYMENT.md`, `docs/DEPLOY.md`, `docs/HOSTING-RELIABILITY.md`, `docs/BACKUP-RESTORE.md`, `docs/CLOUDFLARE-TUNNEL-SETUP.md`:

```text
Internet → Caddy :80/:443
            ├─ /api/v1/*, /health → api:8000 (uvicorn)
            └─ /* → web:3000 (Next standalone)
api / worker / beat → postgres, valkey, minio (internal DNS)
volumes: postgres_data, valkey_data, minio_data, caddy_data
```

### 2.2 Known local / temporary patterns

| Pattern | Status |
| ------- | ------ |
| Mac Mini + Docker Desktop + `restart: unless-stopped` | Documented; survives Terminal close if Docker stays up |
| Cloudflare **Quick Tunnel** | Documented for smoke tests only; URL changes on restart — **not permanent** |
| LaunchAgent for `cloudflared` | Helps process survival; does **not** fix Quick Tunnel URL churn |
| Alembic migrations | Manual: `make prod-migrate` / `alembic upgrade head` |
| Backups | `scripts/backup.sh` / `scripts/restore.sh` (pg_dump + MinIO mirror); cron example exists; **not auto-scheduled in Compose** |

### 2.3 Reliability already present in Compose — Verified (repo)

- `restart: unless-stopped` on prod services  
- Healthchecks on postgres, valkey, minio, api, worker, web, caddy depends_on  
- Celery `task_acks_late`, `task_reject_on_worker_lost`, broker retry on startup  

Missing as first-class cloud features: multi-AZ failover, automated offsite backup jobs, centralized metrics/alerting, blue/green rollback beyond image tags.

---

## 3. Identified problems (vs stated goals)

| Goal | Current gap |
| ---- | ----------- |
| One permanent public URL | Quick Tunnel URLs change; Mac sleep/reboot changes tunnel URL; no cloud DNS by default |
| HTTPS 24/7 | Needs always-on edge (Caddy or Cloudflare) on a machine that never sleeps |
| Backend + frontend reliable | Multi-service; free PaaS sleep breaks sessions, CV jobs, cookies |
| DB + uploads survive redeploy | Compose volumes OK on one VM; ephemeral PaaS disks lose MinIO/local data |
| Auto recovery after crash | Docker restart helps on one host; host reboot needs Docker-on-boot; no multi-node HA |
| ₹0/month | Full always-on multi-service stack is not free on major PaaS without sleep or card |
| No payment method | Strongly conflicts with Always Free VM signup norms and most always-on clouds |

---

## 4. Missing production requirements

Relative to a durable public HR portal:

1. **Always-on host** not tied to a workstation power state.  
2. **Stable DNS hostname** (provider subdomain or registered domain).  
3. **Automated offsite backups** (scripts exist; scheduling/offsite retention not enforced).  
4. **SMTP that works in production** (Mailpit is dev-only).  
5. **Secret management** beyond a file on disk (acceptable for single VM; weaker for multi-service PaaS).  
6. **Observability** (uptime checks, disk alerts, failed Celery task alerts).  
7. **Capacity headroom** for spaCy/OCR + Postgres + MinIO on small free VMs (Assumption: prefer ≥8 GB RAM for comfort; 4 GB is tight).  
8. **PII / compliance posture** for public internet (HR candidate data) — organizational, not just infra.

---

## 5. Deployment dependencies and blockers

### 5.1 Must run continuously

| Service | Continuous? | Why |
| ------- | ----------- | --- |
| `api` | Yes | Sync HTTP API, auth, downloads |
| `web` | Yes | Next standalone server |
| `worker` | Yes | CV processing queue |
| `beat` | Yes | Hourly cleanups / retention |
| `postgres` | Yes (warm preferred) | Source of truth |
| `valkey` | Yes | Auth revocation, rate limits, Celery |
| `minio` or external S3 | Yes (or managed durable object store) | CV blobs |
| Edge (Caddy / Cloudflare) | Yes | TLS + routing |

### 5.2 Could be serverless (with redesign — not this audit’s “exact architecture”)

| Piece | Serverless candidate? | Blocker for *exact* stack |
| ----- | --------------------- | ------------------------- |
| Frontend | Partial (static/SSR edge) | App uses Node standalone + same-origin API proxy assumptions |
| API | Partial (Cloud Run) | Cold starts; still need worker/beat; cookie/proxy topology |
| Celery | No (needs persistent worker) | Core blocker |
| Beat | Cron-as-a-service possible | Would replace Celery beat |
| Postgres | Managed | Free tiers pause / CU limits |
| Files | R2 / S3 | OK via env |

### 5.3 Persistent disks required

- Postgres data  
- Valkey AOF (or accept session/rate-limit loss)  
- MinIO data **or** external object storage  
- Caddy ACME data (if terminating TLS on host)  
- Backup directory (preferably off-box)

### 5.4 Networking

| Need | Services |
| ---- | -------- |
| Internal private network | api ↔ postgres/valkey/minio; worker/beat same |
| Public internet ingress | Caddy (or tunnel) only |
| Public egress | SMTP, optional AI/external APIs, package pulls at build |
| Frontend independent deploy? | **Technically yes**, **practically costly** without reverse-proxy same-site auth |

### 5.5 MinIO → free object storage without code changes

| Target | Feasible without code change? | Notes |
| ------ | ----------------------------- | ----- |
| Cloudflare R2 | Likely yes | Free tier 10 GB-month + ops quotas — Verified (R2 docs); configure S3 endpoint/keys; test path-style + downloads |
| AWS S3 free tier | Trial/credits ≠ permanent free | Card required for GCP/AWS norms |
| Keep MinIO on VM disk | Yes | Simplest for exact architecture |

### 5.6 Migrations and backups — Verified (repo)

| Item | Status |
| ---- | ------ |
| Alembic | Present; applied manually post-deploy |
| Nightly backup script | Present (`scripts/backup.sh`) |
| Restore script | Present (`scripts/restore.sh`) |
| Automated scheduled backup in Compose | **Not** built-in |
| Offsite backup destination | **Not** configured by default |

### 5.7 Deployment blockers summary

1. **Celery worker + beat** refuse pure serverless / sleep-based free hosting.  
2. **Same-origin cookie auth** resists naïve split frontend/API hosts.  
3. **Next.js standalone** resists pure static free hosts without changes.  
4. **pgvector extension** required at migrate time.  
5. **Persistent object storage** required for CVs across redeploys.  
6. **Permanent URL** incompatible with Quick Tunnel.  
7. **₹0 + no payment method + 24/7 always-on VM** is nearly empty set among reputable clouds (Oracle is closest but typically wants a card for verification).  
8. **RAM/CPU** for OCR/spaCy on micro free instances may be insufficient (Assumption; validate with `docker stats`).

---

## 6. Provider comparison

Sources: official pricing/docs fetched or searched on **2026-12-01**. Free trials are **not** treated as permanent free plans.

| Provider | Free tier? | Card required? | Sleep / pause | Persistent disk | DB | Good for *exact* JD Portal? | Charge risks |
| -------- | ---------- | -------------- | ------------- | --------------- | -- | --------------------------- | ------------ |
| **Firebase Hosting** | Yes (Spark): storage/transfer caps | No for Spark | N/A (static hosting) | Hosting files only | Not Postgres | **No** (no FastAPI/Celery/Postgres) | Blaze + Cloud SQL/Run can bill |
| **Cloudflare Pages** | Yes; static requests free | No for Free | N/A | Static assets | No | **No** for this Next standalone+API stack without redesign | Pages Functions count as Workers |
| **Cloudflare Workers** | Yes: 100k req/day, 10 ms CPU | No for Free | Edge invoke | KV/R2 add-ons | D1 ≠ this Postgres model | **No** without rewrite | Workers Paid $5+ if over Free |
| **Cloudflare Tunnel** | Named tunnels free (account limit) | No for Free plan | N/A | N/A (network path) | N/A | **Ingress only**; origin must still run 24/7 | Named Tunnel needs **domain on Cloudflare**; Quick Tunnel not for prod |
| **Render** | Free web/Postgres/KV/static | Not required to try Free; card for paid | Free web **sleeps after 15 min idle**; Free Postgres **expires ~30 days** | Ephemeral FS on free web | Free Postgres temporary | **No** for 24/7 prod | Bandwidth overage bills **if** card on file; else suspend |
| **Railway** | Free: **$1/mo usage**, no card; Trial $5/30d | No for Free/Trial; yes for Hobby+ | Free services **sleep ~5–10 min** without outbound traffic | 0.5 GB volume on Free | DB available; limited | **No** for always-on full stack on Free | Hobby **$5/mo** min for always-on; usage overages |
| **Fly.io** | Free plan: $1 once (no card, 7d) then **$5/mo usage with card** | Card for meaningful monthly free allowance | Machines can stop; volumes still bill | Volumes **$0.15/GB-mo** | Managed PG on Free limits | Possible but **hard to stay ₹0** for multi-machine Compose | Auto move to PAYG when $5 exhausted — surprise bills |
| **Google Cloud** | Always Free e2-micro (1 region) + Cloud Run free quotas; $300/90d trial | **Yes** (billing account) | Cloud Run scales to zero | Persistent disks bill beyond free | Cloud SQL not free permanently | Partial; full Compose on e2-micro **too small** (Assumption) | Easy accidental spend outside free tier |
| **Oracle Cloud Always Free** | Ampere A1 **2 OCPU / 12 GB**, 200 GB block, etc. | **Usually yes** for verification; not charged if Always Free only | Idle Always Free compute may be **reclaimed** (low util 7 days) | Yes (block volumes) | Self-host Postgres on VM | **Best exact-architecture ₹0 candidate** | PAYG if you create non–Always Free resources; capacity errors |
| **Supabase** | Free: 500 MB DB, 1 GB storage, 2 projects | No for Free | **Pauses after ~1 week inactivity** | Managed | Postgres (+ pgvector typically) | DB/storage only; still need compute for API/worker | Pro from ~$25/mo for no pause |
| **Neon** | Free: 1 GB storage/project, 100 CU-hours, no card | No | **Scale to zero after 5 min**; cannot disable on Free | Storage kept | Postgres + **pgvector** supported | DB only; cold starts; CU exhaustion suspends compute | Paid to disable scale-to-zero |
| **Cloudflare R2** | 10 GB-month + Class A/B free ops | Workers/R2 account; paid features need billing | N/A | Object storage | N/A | Good **MinIO replacement** | Ops beyond free tier |
| **Upstash Redis** | Free: 500k commands, 250 MB, no card | No for Free | N/A | Limited | Redis-compatible | **Bad Celery broker on Free** (polling burns commands) | PAYG if card added (all free DBs upgrade) |

### 6.1 Free-tier limitations that matter for JD Portal

- **Sleeping web services** break HR login UX and long CV jobs.  
- **Expiring / pausing databases** risk production data availability.  
- **Command-capped serverless Redis** cannot host Celery workers.  
- **Static-only frontend hosts** do not match current Next standalone design.  
- **Oracle idle reclamation** can delete under-used Always Free VMs — keep light load or heartbeat (ops discipline).  
- **Oracle / GCP “card for verification”** means “no payment method” is often impossible even when monthly charge is ₹0.

---

## 7. Three proposed deployment architectures

### Architecture A — Completely free (technically closest)

**Goal:** ₹0 monthly cloud invoice; keep Compose architecture.

**Service mapping**

| JD Portal component | Mapping |
| ------------------- | ------- |
| Caddy + web + api + worker + beat + postgres + valkey + minio | **Single Oracle Always Free Ampere A1 VM** (2 OCPU / 12 GB) running `docker-compose.prod.yml` |
| Public URL | OCI public IPv4 + DNS A record to free DNS (e.g. provider subdomain) **or** cheap domain |
| TLS | Caddy Let’s Encrypt **or** Cloudflare proxy |
| Backups | Cron `scripts/backup.sh` → Oracle Object Storage Always Free (20 GB) or external free drive |
| SMTP | Brevo/SendGrid/Mailjet free tier or similar |

**Feasibility:** **Conditionally yes** for exact architecture.  
**Limitations:** Card often required at signup; regional capacity; ARM Docker images; idle reclaim; not “no payment method”; ops burden high.  
**Estimated cost:** **₹0/month** compute if Always Free only + **₹0–100/year** DNS depending on hostname strategy.

**Alternative A2 (discouraged for stated goals):** Existing Mac Mini + Docker. Fails “no Mac dependency” and permanent URL unless Named Tunnel + domain.

### Architecture B — Hybrid free frontend / managed free data + minimal paid compute

**Goal:** Minimize paid surface while accepting some free-tier sleeps are unacceptable for workers.

**Service mapping**

| Component | Mapping |
| --------- | ------- |
| Frontend | Keep on same always-on compute as API (**recommended**) — pure Cloudflare Pages not compatible without changes |
| API + worker + beat + valkey | **Small paid always-on** (Render paid web+worker, Railway Hobby, Fly Machines, or tiny VPS) |
| Postgres | Neon Free **or** Supabase Free (**not** ideal for 24/7: scale-to-zero / weekly pause) → better: Postgres on same VPS |
| Files | **Cloudflare R2** free tier (replace MinIO via env) |
| Edge URL | Cloudflare DNS + HTTPS on custom/free hostname |
| Celery broker | Valkey on VPS (not Upstash Free) |

**Reality check:** A hybrid that puts only the Next static assets on Pages **still** needs paid always-on for API/worker. Putting DB on Neon Free saves little if API keeps the DB warm 24/7 (burns CU-hours) — Assumption: 24/7 API traffic prevents scale-to-zero and may exhaust Free CU.

**Estimated cost:** **~$5–25 USD/month (≈ ₹450–2,250)** depending on provider RAM, **plus** optional domain.

### Architecture C — Low-cost production with persistent infrastructure (recommended default)

**Goal:** Reliable 24/7, permanent URL, data safety, minimal ops surprises.

**Service mapping (single VM Compose — matches repo design)**

| Component | Mapping |
| --------- | ------- |
| All Compose services | **One VPS** ≥ 2 vCPU / **8 GB RAM** / 40–80+ GB SSD (4 GB possible but tight — Assumption) |
| Edge | Caddy on VM **or** Cloudflare proxy/Tunnel in front |
| DNS | Purchased domain **or** stable provider subdomain |
| Backups | Nightly `backup.sh` → offsite (another region / R2 / Backblaze) |
| Monitoring | UptimeRobot/Better Stack free ping on `/health` |
| SMTP | Transactional free tier until volume requires paid |

**Estimated cost**

| Item | Monthly (INR, approx.) |
| ---- | ---------------------- |
| VPS 2 vCPU / 4–8 GB (India or nearby) | **₹400–900** (verify live quotes; India DC providers often quote in this band) |
| Domain (amortized) | **₹30–100** |
| Object storage (if external) | **₹0** within R2 free |
| SMTP | **₹0** within free tier |
| **Total** | **~₹450–1,000/month** typical |

**Oracle Always Free** remains the ₹0 special case of Architecture C when capacity and account rules cooperate.

---

## 8. Estimated monthly cost in INR (summary)

| Architecture | Typical monthly | Payment method | 24/7 + permanent URL |
| ------------ | --------------- | -------------- | -------------------- |
| A Oracle Always Free | **₹0** (+ domain optional) | Usually card on file | Yes if VM stays provisioned |
| A Mac Mini + Quick Tunnel | ₹0 cloud | No | **No** (URL / power) |
| B Hybrid | **₹450–2,250+** | Yes for always-on piece | Yes if compute paid |
| C Small VPS Compose | **₹450–1,000** | Yes | Yes |
| Naïve all-free PaaS mashup | ₹0 | Often no | **No** (sleep/expiry) |

---

## 9. Free-tier limitations (cross-cutting)

1. Sleep ≠ production ATS.  
2. Free Postgres expiry/pause ≠ durable hiring data plane.  
3. Free Redis command caps ≠ Celery.  
4. Free static hosts ≠ Next standalone + first-party auth cookies.  
5. Free trials (GCP $300, Railway $5, etc.) are temporary.  
6. “Card required but ₹0 charged” is **not** the same as “no payment method.”  
7. Idle Always Free VMs can be reclaimed (Oracle).  
8. Bandwidth/build minute overages can suspend or bill depending on whether a card is on file.

---

## 10. Recommended architecture

**Primary recommendation:** **Architecture C on one always-on VM**, preferring:

1. **Try Oracle Always Free Ampere A1 (2 OCPU / 12 GB)** first for ₹0 compute — best match to existing `docker-compose.prod.yml` and internal docs (`docs/DEPLOY.md`).  
2. If capacity/signup/idle policy fails → **paid VPS (~₹450–1,000/month)** in a nearby region with Docker Engine + Compose.  
3. Keep **MinIO on volume** initially; optionally move CVs to **R2** later via env only.  
4. Use **Caddy + permanent DNS name**; optionally Cloudflare proxy for WAF/CDN.  
5. Schedule **encrypted offsite backups**; never rely on a single disk.  
6. Reject Quick Tunnel for production URLs.

**Why not Hybrid-first?** Extra moving parts (Neon cold starts, split networking, Celery+managed Redis pitfalls) for little savings versus one VM that already matches the repo.

---

## 11. Permanent URL strategy

| Method | Permanent? | HTTPS | Cost | Mac dependency | Notes |
| ------ | ---------- | ----- | ---- | -------------- | ----- |
| Cloudflare Quick Tunnel (`*.trycloudflare.com`) | **No** | Yes | ₹0 | Yes if origin is Mac | **Disallowed** for this audit’s production goal |
| Cloudflare **Named** Tunnel + hostname on your zone | Yes | Yes | Tunnel ₹0; **domain** usually paid | Only if origin is always-on | Requires domain added to Cloudflare |
| Caddy + public IP + DNS A/AAAA | Yes | Let’s Encrypt | IP free on VM; domain optional/paid | No if VM is cloud | Simplest with Oracle/VPS |
| Provider subdomain (`*.onrender.com`, `*.fly.dev`, etc.) | Yes while service exists | Yes | Often ₹0 with paid/free service | No | Still need always-on plan for no-sleep |
| Custom domain | Yes while renewed | Yes | **~₹300–1,200+/year** typical retail (Assumption; shop registrars) | No | Best brand/HR professionalism |

**Requirements checklist**

- [ ] Hostname never changes across reboot  
- [ ] HTTPS automatic renewal  
- [ ] `CORS_ORIGINS` / `WEB_BASE_URL` / `DOMAIN` match the public URL  
- [ ] Origin not a sleeping laptop  
- [ ] No terminal-attached process as the only supervisor (use systemd/Docker restart policies)  
- [ ] No Quick Tunnel  

**Subdomain vs custom domain:** Provider subdomains are fine for internal tools; custom domains cost renewal but look professional and avoid vendor hostname lock-in aesthetics. Cloudflare Free can proxy either.

---

## 12. Migration complexity

| Path | Complexity | App code changes? | Compose changes? | Main work |
| ---- | ---------- | ----------------- | ---------------- | --------- |
| Lift-and-shift Compose → Oracle/VPS | **Low–medium** | No | No (ideal) | VM hardening, DNS, secrets, backups, ARM testing if A1 |
| MinIO → R2 | **Low** | No (env) | Optional remove minio services | Endpoint/auth testing, download path |
| Split web to Pages + API elsewhere | **High** | Likely yes | Yes | Auth cookies, CORS, rewrites — avoid for v1 |
| Celery → serverless queues | **High** | Yes | Yes | Out of scope |
| Postgres → Neon/Supabase | **Medium** | No if pgvector OK | Yes | Connection pooling, cold start, CU/pause policy |

---

## 13. Deployment risks

| Risk | Severity | Mitigation |
| ---- | -------- | ---------- |
| Host sleep / power loss (Mac) | High | Use cloud VM |
| Quick Tunnel URL churn | High | Named Tunnel or public DNS |
| Free PaaS spin-down mid-CV-parse | High | Always-on worker |
| Disk full (CVs + Postgres) | High | Monitoring + R2 + retention |
| Oracle capacity / reclaim | Medium–high | Heartbeat load; backups; paid VPS fallback |
| Accidental PAYG resources | High | Budgets/alerts; only Always Free shapes |
| Secret leakage in logs/env | High | `generate-secrets.sh`; never commit `.env` |
| Restore untested | High | Quarterly restore drill |
| Under-provisioned RAM (spaCy/OCR) | Medium | 8–12 GB class; concurrency=1 already set |
| SMTP deliverability | Medium | Authenticated provider + SPF/DKIM |
| Single-VM SPOF | Medium | Backups + documented rebuild time |

---

## 14. Reliability and data safety audit

| Area | Current state | Production gap |
| ---- | ------------- | -------------- |
| DB persistence | Docker volume | Need host disk backups + offsite |
| Upload persistence | MinIO volume | Same; or R2 |
| Backup/restore | Scripts exist | Automate + offsite + encrypt |
| Restart policies | `unless-stopped` | Enable Docker on boot |
| Healthchecks | Present | External uptime monitor |
| Celery recovery | acks_late + restart | Monitor queue depth |
| DB connection failures | App-level / Depends | Connection pool + alerts |
| Rollback | Image rebuild/tag | Pin image digests |
| Logging/monitoring | Container logs | Centralize; no PII in logs (project rule) |
| Secrets | `.env` on host | Restrict perms; optional secret manager later |

---

## 15. Step-by-step future deployment plan

*(Planning only — do not execute as part of this audit.)*

### Phase 0 — Decide host

1. Attempt Oracle Always Free A1 (2 OCPU / 12 GB) in a capacity-available AD.  
2. If blocked → order a small VPS (prefer ≥8 GB RAM).  
3. Create budget alerts if any card is on file.

### Phase 1 — Base VM

1. Ubuntu 22.04+ (or Oracle Linux), harden SSH, enable firewall (80/443 only public).  
2. Install Docker Engine + Compose v2.  
3. Clone repo; `cp .env.production.example .env`; run `scripts/generate-secrets.sh`; set `DOMAIN`, CORS, SMTP.

### Phase 2 — DNS + TLS

1. Point stable hostname at VM (or configure Cloudflare Named Tunnel — **not** Quick Tunnel).  
2. Use default `Caddyfile` for Let’s Encrypt **or** Cloudflare Full/Strict proxy.  
3. Confirm `https://$DOMAIN/health` and login cookie behaviour.

### Phase 3 — Data plane

1. `docker compose -f docker-compose.prod.yml up -d --build`  
2. `alembic upgrade head` + `init_admin` + `reference_data`  
3. Verify CV upload → worker parse → download via API.

### Phase 4 — Safety

1. Install cron for `scripts/backup.sh`; copy encrypted artifacts off-box.  
2. Practice `scripts/restore.sh` on a throwaway VM.  
3. Add external uptime check; disk/RAM alerts.  
4. Document rebuild runbook (RTO/RPO targets).

### Phase 5 — Optional optimizations

1. Move bucket to R2 (env-only).  
2. Enable Cloudflare WAF rate limits at edge.  
3. Only then consider splitting services (usually unnecessary).

---

## 16. Final verdict (restated)

### Can this exact JD Portal architecture run permanently at ₹0/month?

**Not in the strict sense demanded by all constraints together** (permanent URL + HTTPS + 24/7 + durable DB/files + crash recovery + **no payment method** + zero rupees).

- **If “₹0 invoice” is enough and a verification card is acceptable:** **Oracle Cloud Always Free** running the existing Compose stack is the only mainstream option that can host the **exact** architecture without rewriting services — with capacity, idle-reclaim, and ARM/ops caveats.  
- **If “no payment method” is mandatory:** you are limited to **hardware you already own** or sleep-prone free PaaS pieces that **fail** 24/7/Celery/permanent-URL goals.  
- **Minimum-cost reliable path:** one always-on VM (Oracle ₹0 if obtainable, else **~₹450–1,000/month** VPS) + stable DNS + automated offsite backups.  
- **Components that typically require payment (or owned hardware):** always-on compute for API/web/worker/beat; often a domain; optionally paid SMTP at scale.  
- **Components that can stay free:** Cloudflare DNS/proxy/Tunnel (not Quick), R2 free storage tier, many SMTP free tiers, Caddy/Let’s Encrypt.

**Do not treat Cloudflare Quick Tunnel, Render Free sleep, Railway Free sleep, Neon scale-to-zero, or Supabase weekly pause as permanent production hosting for this ATS.**

---

## Appendix A — Key repository references

- `docker-compose.prod.yml`, `docker-compose.yml`  
- `Caddyfile`, `Caddyfile.tunnel`  
- `.env.example`, `.env.production.example`  
- `apps/api/Dockerfile`, `apps/web/Dockerfile`  
- `apps/api/pyproject.toml`, `apps/web/package.json`  
- `apps/api/app/workers/celery_app.py`, `apps/api/app/core/storage.py`  
- `docs/DEPLOY.md`, `docs/PRODUCTION-DEPLOYMENT.md`, `docs/HOSTING-RELIABILITY.md`, `docs/BACKUP-RESTORE.md`

## Appendix B — Official documentation consulted (audit date 2026-12-01)

- Oracle Always Free resources & Free Tier FAQ  
- Render Free instance docs & pricing  
- Railway Free / Hobby pricing docs  
- Fly.io Free plan & resource pricing  
- Neon pricing / pgvector docs  
- Supabase pricing & free project pausing  
- Firebase pricing (Spark vs Blaze)  
- Google Cloud Free Tier / Cloud Run pricing  
- Cloudflare Workers, Pages, R2, Tunnel (Quick vs named) docs  
- Upstash Redis billing & Celery integration notes  

*End of audit.*
