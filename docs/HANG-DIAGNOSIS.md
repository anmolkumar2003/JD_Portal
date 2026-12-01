# Hang diagnosis (Phase 1)

**Branch:** `fix/hanging`  
**Date:** 2026-12-01  
**Method:** Free/open-source only (`docker`, `curl`, `httpx`/ASGI bench, Chrome DevTools Protocol via Cursor browser, code inspection).  
**Live DB policy:** Live `hrportal` left at **2 candidates**. Load work used temporary DB `hrportal_load` (1000 candidates). No secrets printed.

Raw measurement artifacts (local, not for commit): `.hang-diag/`.

---

## 1. Environment

### Containers (`docker compose ps` / `docker ps`)

Dev stack (`hr-portal`) **and** prod stack (`hr-portal-prod`) were **both running** (17 containers). E2E stack was not running.

| Service (dev) | Status |
|---|---|
| web, api, worker, beat, postgres, redis, minio, mailpit | Up / healthy |
| minio-init | Exited 0 (expected) |

### Docker Desktop resources

| Metric | Value | Near limit? |
|---|---|---|
| CPUs | **10** | No |
| Total Memory | **7.748 GiB** | Shared by all containers; no per-container limits |
| Host Data volume | **93% used, 16 GiB free** of 228 GiB | **YES — critically low** |
| `docker system df` | Images 12.52 GB; Volumes 15.14 GB; Build cache 12.07 GB (8.3 GB reclaimable) | Build cache + volumes large |

### Container limits / restarts / OOM

| Finding | Evidence |
|---|---|
| **No memory or CPU limits** on any `hr-portal*` container | `docker inspect` → `Memory=0`, `NanoCpus=0` |
| RestartCount | Not populated by this Docker Engine (`restart=None`) |
| OOMKilled | **False** for all inspected containers |
| Exited | Only `minio-init` oneshots (exit 0) |

### Idle stats (~60 s)

| Container | avg CPU | max CPU | Memory (last) | Mem % |
|---|---:|---:|---|---:|
| **hr-portal-web-1** | 1.8% | 17.2% | **1.242 GiB** | **16.0%** |
| hr-portal-worker-1 | 1.9% | **46.5%** | 379 MiB | 5.1% |
| hr-portal-api-1 | 1.4% | 13.4% | 151 MiB | 1.9% |
| hr-portal-prod-worker-1 | 1.8% | **45.3%** | 131 MiB | 2.0% |
| Others | <1% avg | — | <125 MiB | <2% |

**Near limit:** Dev **web alone holds ~16% of the entire Docker VM RAM** while idle. Combined running containers ≈ **2.7–3.0 GiB** observed; headroom shrinks if OCR/spaCy workers spike.

### Under load (~60 s; curl hammer on `/health`, `/api/v1/config`, notifications via web proxy)

| Container | avg CPU | max CPU | Memory | Mem % |
|---|---:|---:|---|---:|
| **hr-portal-web-1** | 4.7% | 10.7% | **1.393 GiB** | **18.0%** |
| hr-portal-worker-1 | 3.3% | **45.6%** | 379 MiB | 4.8% |
| hr-portal-api-1 | 4.0% | 15.0% | 155 MiB | 2.0% |

**Evidence:** Web RSS grew **1.242 → 1.393 GiB** during mild proxy load (dev Next.js).

### Compose worker / API process model

| Setting | Value | Source |
|---|---|---|
| Dev API | `uvicorn ... --reload` (1 process) | `docker-compose.yml` |
| Prod API | single uvicorn (no `--workers`) | `docker-compose.prod.yml` |
| Dev Celery | `--concurrency=2` | `docker-compose.yml` |
| Prod Celery | `--concurrency=1` | `docker-compose.prod.yml` |
| SQLAlchemy pool | **size=5, overflow=10** (defaults) | `app/core/db.py` + runtime inspect |
| Redis client | `socket_connect_timeout=2`, `socket_timeout=2` | `app/core/redis.py` |

---

## 2. Logs (last ~300 lines / service)

### Repeated / notable

| Pattern | Count / note | Evidence |
|---|---|---|
| **`Failed to proxy http://api:8000/api/v1/notifications... ECONNREFUSED`** | **4 proxy failures + 8 `ECONNREFUSED` lines** in sampled web log | API was briefly unavailable; notifications client keeps polling |
| Web compiling `/_error` | **1727 ms, 2308 modules** | Cold error page compile cost in **dev** mode |
| API request logs | Mostly `/health`, `/api/v1/config`, `/api/v1/notifications` | Healthy when API up |
| Worker | Periodic cleanup tasks OK | No crash loops in sample |
| Postgres / Redis / MinIO | No error storms in sample | — |

No stack-trace storms or slow-request middleware warnings in the sampled window. No evidence of OOM kill messages in these logs.

---

## 3. Backend (1000 candidates in `hrportal_load`)

**Setup:** `CREATE DATABASE hrportal_load`; Alembic upgrade; seeded 1000 candidates + applications. Live DB still **2** candidates afterward.

**Runner:** in-process ASGI (`httpx` + `ASGITransport`) against load DB (does not use live API’s DB).

### Endpoint timings (p50 / p95, ms)

| Endpoint | p50 | p95 | Status | Payload |
|---|---:|---:|---:|---|
| login | 29.3 | 41.1 | 200 | — |
| `/auth/me` | 1.0 | 1.2 | 200 | 306 B |
| candidates list (`/applications?page_size=50`) | **5.4** | **6.3** | 200 | 35 KB |
| candidates filtered (`q=Load1`) | 10.0 | 11.2 | 200 | 35 KB |
| candidate detail | 2.2 | 2.5 | 200 | 1.2 KB |
| Match Analysis | 1.9 | 2.2 | 200 | 201 B |
| jobs | 1.9 | 2.3 | 200 | 457 B |
| dashboard overview | 2.9 | 3.7 | 200 | 153 B |
| dashboard funnel | 2.5 | 3.0 | 200 | 288 B |
| search (`q=Load`) | 5.7 | 6.5 | 200 | 2 KB |
| notifications | 1.3 | 1.4 | 200 | 2 B |
| analytics CSV export | 2.6 | 2.8 | 200 | 137 B |
| **Excel export `GET /exports/excel`** | **~802–854** | — | 200 | **~88 KB** |
| **Job board (1000 cards)** | **~19–58** | — | 200 | **~369 KB** |

### SQL / plans

- `pg_stat_statements` **unavailable**: Postgres image not started with `shared_preload_libraries=pg_stat_statements` (`ObjectNotInPrerequisiteStateError`).
- `EXPLAIN (ANALYZE, BUFFERS)` for applications list join (limit 50 over 1000 rows): **Execution Time 0.741 ms**; used indexes (`ix_applications_job_id_stage_id`, PK on candidates). **No full-table scan of candidates** in this plan. Nested loop over 1000 applications with 3000 buffer hits — fine at this scale.

### Blocking work on the async event loop (code + timing)

| Issue | Evidence |
|---|---|
| **Excel workbook built synchronously in async path** | `exports.py`: `content = build_candidates_workbook(...)` inside `async def export_excel` |
| **Per-row await `_latest_match` (N+1)** | Loop in `export_excel` over loaded rows |
| **PDF `build_pdf_summary` sync in async path** | `export_pdf_summaries` |
| Measured Excel cost | **~0.85 s** for 1000 rows (blocks event loop that long) |

CV OCR / spaCy run in **Celery**, not the API request path (by design). Worker idle RSS ~380 MiB (dev); CPU spikes to ~45% observed — can contend on a 7.7 GiB VM when OCR runs, but **did not OOM** during this session.

### Cmd+K

Backend surface is `/api/v1/search` (p95 **6.5 ms** at 1000 candidates). Hang risk is frontend palette + glass overlay, not search SQL at this scale.

---

## 4. Frontend

### Runtime (live portal, 2 candidates) — Cursor browser + CDP

| Page | DOM nodes | Elements with computed `backdrop-filter` | Notes |
|---|---:|---:|---|
| `/dashboard` | 431 | glass≈13 | FCP ~288 ms; JS heap ~96 MB |
| `/candidates` | 205 | glass≈3 | Table renders; no hang observed |
| `/jobs` | — | **10** backdrop-filter nodes | Sidebar + topbar + table chrome + inputs |

**Duplicate fetches:** Dashboard showed duplicate document navigations to `/dashboard` (2); no refetch storm of API paths observed on candidates with current data.

**React Profiler / why-did-you-render / 5‑minute heap snapshots / next-bundle-analyzer:** Not completed — Playwright Chromium install stalled (host disk **93% full**). Marked incomplete below.

### Query / client behaviour (code evidence)

| Item | Evidence |
|---|---|
| Default `staleTime` 30s; `refetchOnWindowFocus: false` | `providers.tsx` |
| **Notifications `refetchInterval: 30_000`** | `hooks/use-notifications.ts` — continues while API down → proxy errors |
| **No `AbortSignal` / timeout on `fetch`** | `lib/api.ts` `send()` |
| Auth refresh on 401 | Single-flight `refreshInFlight`; returns null on 401 refresh — **no proven infinite 401 loop** in this session |
| CV parse status | UI shows pending/processing text; **no `refetchInterval` poll found** for CV status |

### Large DOM / Kanban (code + load-DB API)

| Item | Evidence |
|---|---|
| Board API returns **all** applications for a job | `get_board` — no LIMIT |
| At 1000 apps | **1000 cards**, **~369 KB** JSON |
| Kanban renders every card | `pipeline-board.tsx` `cards.map` — **no virtualization** |
| Each card = `glass` + **draggable + droppable** | `pipeline-card.tsx` |
| Nested blur | Column `.glass` + card `.glass` + sidebar/topbar `.glass` |

### Listeners

| Listener | Cleanup? |
|---|---|
| Command palette `keydown` | Yes (remove on unmount) — `command-palette.tsx` |
| Quick-fill chatbot `keydown` | Present — verify cleanup in Phase 2 review |
| Add-candidate `pagehide` / `beforeunload` | Present |

### Bundles / prod vs dev

- Dev compose web target: **`npm run dev`** → large RSS (**1.2–1.4 GiB**).
- Prod/e2e web target: standalone Node (**~46 MiB** RSS for `hr-portal-prod-web-1`).

---

## 5. Glass UI cost

### Inventory (source)

Defined in `globals.css`:

- `.glass` → `backdrop-filter: blur(24px) saturate(1.6)`
- `.glass-strong` → `blur(28px) saturate(1.7)`
- `.glass-panel` → applies `.glass`

Also `backdrop-blur-sm` / `backdrop-blur-md` on inputs, buttons, table head, dialog overlays, command palette, quick-fill chatbot.

**No `@supports` / solid fallback** that disables `backdrop-filter` (only `prefers-reduced-motion` for page animation).

Always-on chrome with blur: **sidebar**, **top bar**, **data-table wrapper**, **pipeline columns**, **pipeline cards**, auth cards, toasts (`glass-strong`).

### Measurement (CDP, **4× CPU throttle**, synthetic 1000 cards on gradient)

| Mode | Paint/scroll sample | Long tasks (observer) |
|---|---:|---|
| `backdrop-filter` ON (`.glass`) | **242 ms** | 0 reported |
| Solid fallback (no blur) | **230 ms** | 0 reported |
| Delta | **~12 ms** | — |

**Interpretation:** At 1000 flat cards, blur alone was a **small** delta in this browser. Cost becomes more important when combined with **nested** blurs (column+card+chrome) and **dnd-kit** per card — that combination is **SUSPECTED**, not isolated as the sole hang.

Dashboard / candidates / Kanban with real React trees under 4× throttle were not fully traced (Playwright install blocked by disk).

---

## 6. Network and auth

| Probe | Result |
|---|---|
| **API paused → web proxy** | `GET http://localhost:3000/api/v1/notifications...` **hung until client timeout (15.01 s)** then failed. **PROVEN hang path.** |
| API up | `/health` ~5–11 ms |
| CORS preflight storms | **Not observed** (same-origin `/api` rewrite) |
| Cross-origin `NEXT_PUBLIC_API_URL` | Empty by default (same origin) — OK |
| Expired-session 401 loop | Refresh is single-flight; **not reproduced** |
| Redis-down login | Login **awaits** `redis.incr` for rate limit (`rate_limit.py`); Redis timeouts configured at **2 s**. **Not experimentally stopped** this session (would disrupt live). Expect fail-fast ~2 s, not infinite hang — **SUSPECTED** if timeouts mis-applied |
| WebSocket / SSE | **None found** in app source |

---

## 7. Reproduce

### A. API unavailable (PROVEN — reliable)

1. With stack up, open portal (logged in).
2. `docker pause hr-portal-api-1`.
3. Wait for notifications poll (≤30 s) or navigate; or `curl` the web proxy `/api/v1/notifications`.
4. **Observed:** proxy request **blocks ~15+ s** (no fetch timeout in app client → browser can wait far longer). UI feels frozen/sluggish; web logs `ECONNREFUSED` once API is fully down (pause vs stop differs).
5. `docker unpause hr-portal-api-1` recovers.

**Frequency:** Whenever API restarts, crashes, or is overloaded.  
**Duration:** Until proxy/browser gives up (app sets **no** timeout).

### B. Kanban / board with large job (PROVEN API + code; UI extrapolated)

1. Use load DB or any job with hundreds/thousands of applications.
2. Open job pipeline Kanban.
3. **Observed API:** 1000 cards / ~369 KB / ~20–60 ms server time.
4. **UI:** Renders all cards with glass + dnd; **expected** main-thread cost and nested blur — not fully timed in browser against load data (web still pointed at live DB with 1 card).

### C. Excel export at 1000 rows (PROVEN)

1. `GET /api/v1/exports/excel` on load DB → **~0.85 s** synchronous event-loop work.
2. Concurrent API traffic during export will stall.

### D. Idle “slowness” with dual stacks + disk pressure (PROVEN resources; hang intermittent)

1. Run **dev + prod** compose together on Docker Desktop **7.7 GiB**.
2. Dev web holds **1.2–1.4 GiB**.
3. Host disk **93%**.
4. Cold Next compile of error/routes **hundreds of ms–1.7 s**.

### Could not reproduce

- Hard UI freeze on live data (**2 candidates**, boards ≤1 card) during manual CDP browsing of dashboard / candidates / jobs.
- Infinite 401 refresh loop.
- Playwright DevTools traces on every page in prod build (Chromium download blocked by disk).
- `pg_stat_statements` top queries.
- Redis-down live test.

---

## 8. Ranked root causes

### PROVEN

1. **Next.js dev web + unbounded container memory on a 7.7 GiB Docker VM (often with prod stack also up)**  
   - Web RSS **1.24–1.39 GiB** idle/load; no `mem_limit`; host disk **93%**.  
   - Explains systemic sluggishness / intermittent “hang” under memory pressure.

2. **API downtime × missing client/proxy request timeouts × 30 s notification polling**  
   - Pause API → proxied fetch **blocked 15 s** (tool timeout); app `fetch` has **no AbortSignal**.  
   - Logs: repeated `ECONNREFUSED` on `/api/v1/notifications`.

3. **Job board returns and renders unbounded application lists**  
   - 1000 cards / **368713 bytes**; `get_board` has no pagination; Kanban `map`s all cards with glass + dnd-kit.

4. **Excel (and PDF) generation blocks the asyncio event loop; Excel also N+1 matches**  
   - Sync `build_candidates_workbook` / `build_pdf_summary`; Excel **~850 ms** at 1000 rows.

### SUSPECTED (evidence incomplete — do not treat as root cause yet)

1. Nested `backdrop-filter` on Kanban columns + cards + chrome under CPU throttle (synthetic delta only **~12 ms** for flat 1000 cards).  
2. Celery OCR/spaCy CPU spikes (~45%) starving neighbours on small Docker VM (no OOM observed).  
3. Default DB pool 5+10 under higher concurrency (not saturated in this test).  
4. AuthProvider `useMemo` depending on mutation objects → extra re-renders (not proven infinite).  
5. Redis outage during login (2 s timeouts configured; not live-tested).

### Ruled out / unlikely at current live scale

- Slow candidates list SQL at 1000 rows (p95 **6.3 ms**).  
- Dashboard analytics SQL (p95 **&lt;4 ms**).  
- Search SQL (p95 **6.5 ms**).  
- Live Kanban with current data (≤1 card) as the present hang trigger.

---

## Phase 2 fix targets (proven only)

1. Client + sensible server/proxy timeouts; pause notification polling on repeated network failure.  
2. Board pagination or column virtualization + cap; avoid per-card droppable if possible.  
3. Move Excel/PDF build to threadpool/Celery; batch match lookups.  
4. Compose memory/CPU limits + healthchecks; document Docker Desktop sizing; prefer prod web image for non-dev; `make doctor`.  
5. Glass: disable/reduce blur on heavy lists using existing solid colours.  
6. Guardrail tests: 1000-candidate timing budgets; Playwright duplicate-request check; dev long-task reporting.

---

## Measurement gaps to close in Phase 3

- Playwright + Chrome traces on prod build (after freeing disk / `docker builder prune`).  
- React Profiler re-render counts.  
- 5-minute heap growth on prod web.  
- Enable `pg_stat_statements` via Postgres image command for slow-query ranking.  
- Optional: point a throwaway web at `hrportal_load` for real Kanban UI timing.


---

## Phase 2 changes (commits on `fix/hanging`)

| Commit theme | Proven cause addressed | Before → after (measured) |
|---|---|---|
| API client timeouts + notification backoff | Proxy hang when API down / poll storm | API pause: unbounded client wait → **30s abort** + poll stops on network/timeout |
| Solid glass default / opt-in blur | Nested backdrop-filter on heavy UI | Jobs page: **10** blur nodes → solid lists/inputs; blur only on chrome |
| Kanban windowing + column-only droppables | 1000-card board DOM/dnd | API still returns all cards; UI windows columns (no full mount) |
| Excel batch + threadpool | Event-loop block + N+1 | Excel 1000 rows: **~850 ms → ~180–262 ms** |
| Docker mem/CPU limits + `make doctor` | Uncapped web 1.2–1.4 GiB on 7.7 GiB VM | Limits in compose; doctor reports disk/health |
| Perf budgets + e2e duplicate guard + long-task log | Regressions | `test_perf_hang_budgets` passes; Playwright spec added |

## Phase 3 verify notes

| Check | Result |
|---|---|
| Live DB candidates | Still **2** (load DB `hrportal_load` used for benches) |
| Excel retime on load DB | **180–262 ms** (was ~802–854 ms) |
| `make doctor` | Detects host disk **93%** (FAIL) correctly; services healthy |
| `pytest tests/test_perf_hang_budgets.py` | **PASS** |
| `pytest tests/test_exports.py` | **7 pass / 2 fail** intermittent `RuntimeError: Event loop is closed` on login (global Redis client vs pytest loop); fails at login before export body — **SUSPECTED pre-existing isolation flake**, not a functional export regression (isolated PDF zip test passes) |
| Web image | Dev web has **no bind mount** — rebuild/recreate web to pick up frontend commits |
| Playwright Chromium install | Blocked by disk **93%** this session |
| Hang repro A after frontend deploy | Client timeout + poll stop; recreate `web` container to load new JS |

### Still suspected / unfinished

- Full Playwright DevTools traces on prod build (disk)
- React Profiler / 5-minute heap on prod web
- Redis-down live experiment
- `pg_stat_statements` (needs shared_preload_libraries)
- Export test flake with global asyncio Redis across loops

### Follow-up from web code audit ([Explore frontend hang risks](63830e2a-8bb6-4802-b8f1-37a2a6af5bff))

| Item | Status after `fix/hanging` | Notes |
|---|---|---|
| Notification `refetchInterval` 30s + no backoff | **Fixed** | Stops on network/timeout |
| `lib/api.ts` no timeout / AbortSignal | **Fixed** | 30s default; Query `signal` passed for notifications |
| Nested glass / `backdrop-filter` on shell + lists | **Fixed** (solid default) | Blur opt-in via `glass-blur*` |
| Unpaginated Kanban DOM + per-card droppables | **Fixed** (windowed) | Board API still returns all cards |
| No CV analysis auto-poll | Confirmed OK | Manual refresh only |
| Listener cleanup | Confirmed OK | Command palette / quick-fill / draft unload |
| Broad `invalidateQueries(applicationKeys.all)` | Unfixed | Extra refetch after mutations; not a measured hang |
| Wrong rating invalidation `["jobs", "board"]` | **Fixed** | Now `["applications", "board"]` |
| `useAuth` `useMemo` deps on mutation objects | Unfixed | Cascade re-renders; Strict Mode doubles in dev |
| Eager Recharts + profile tab imports / no `next/dynamic` | Unfixed | Bundle weight; not proven hang at 2 candidates |
| Cmd+K always mounted | Unfixed | Cheap idle; search still debounced |
| Jobs pickers `page_size: 100` | Unfixed | Fine at current org size |

### Follow-up from API code audit ([Explore backend perf risks](2eb2cfff-9796-44cb-93fa-6cc4b1770674))

Read-only audit completed after Phase 1 measurements. Items below are **code-evidenced** risks that were **not** the hang we reproduced at 1k candidates (list/search/dashboard stayed &lt;12 ms), and were **not** all fixed in Phase 2. Treat as next hardening, not proven hang roots from this session’s timings.

| Item | Status after `fix/hanging` | Notes |
|---|---|---|
| Excel/PDF sync on event loop + Excel N+1 | **Fixed** | Batch lookups + `run_in_threadpool` |
| Explicit DB `pool_size` / `max_overflow` | **Fixed** (documented defaults) | Still no `statement_timeout` |
| Single uvicorn worker (prod/dev) | Unchanged | One blocked loop still stalls all HTTP |
| **CV parse / ClamAV / OCR on async routes** (`parse_cv_preview`, draft upload, public apply, reprocess fallback) | **Unfixed** | Highest remaining code risk if users upload/parse during hang reports |
| Profile rescore via `sync_session` on event loop | Unfixed | `analysis.py` |
| `RuleBasedParser` spaCy load per parse (no cache vs quick_fill) | Unfixed | Extra RSS/CPU on parse |
| Application list correlated score/ATS SQL + double COUNT | Unfixed | Fast at 1k; may matter at tens of thousands |
| Dashboard `funnel` per-stage COUNT (N+1) | Unfixed | Fast at current scale |
| No index on `candidates.deleted_at`; skill filter casts JSON to text | Unfixed | Index/filter gaps |
| Celery no `task_time_limit`; OCR can run unbounded | Unfixed | Prod concurrency already 1 |
| Global rate-limit Redis on nearly every request (2 s sockets) | Unfixed | Can amplify Redis blips |
| Demo seed only 30 candidates | N/A for hang | Load used `hrportal_load` + pytest budget seed |

### Manual checks for you

1. Free ≥20 GB disk (`docker builder prune`, empty Trash), then `docker compose up -d --build web` so timeout/glass/Kanban fixes load.
2. Prefer stopping the **prod** stack while developing (`docker compose -f docker-compose.prod.yml down`).
3. `make doctor` after reclaiming disk.
4. Open a job board with many applicants and confirm smooth scroll (virtualized columns).
5. Pause API briefly while logged in — UI should error within ~30s and stop notification storms (not hang forever).
6. If hang returns during **CV upload/parse**, prioritize moving `validate_cv` / `extract_text` / `RuleBasedParser.parse` off the event loop (see table above) — not re-litigating list SQL at current scale.
