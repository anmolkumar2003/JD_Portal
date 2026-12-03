# Oracle Cloud Always Free — Deployment Readiness

**Project:** JD Portal (ATS)  
**Companion audit:** [PRODUCTION_HOSTING_AUDIT.md](./PRODUCTION_HOSTING_AUDIT.md)  
**Date:** 2026-12-01  
**Scope:** Read-only readiness for Oracle Ampere A1 (ARM64) + fallback VPS.  
**Constraints honored:** No deploy, no cloud resources, no application code changes, no Compose edits.

**Evidence labels:** **Verified (repo)** · **Verified (docs)** · **Assumption** · **Not verified live** (no ARM build/run in this pass)

---

## Executive summary

The production Compose stack is **structurally ready** to lift onto a single Oracle Always Free Ampere A1 VM (2 OCPU / 12 GB). Core images and Python/Node bases are multi-arch. **Hard blockers remain operational**, not architectural: no permanent hostname/SMTP/offsite backups yet, OCI capacity/account must succeed, and **ARM64 image builds have not been executed live** on Ampere.

| Decision | Recommendation |
| -------- | --------------- |
| Primary host | Oracle `VM.Standard.A1.Flex` Ubuntu **22.04/24.04 aarch64**, **2 OCPU / 12 GB**, boot volume **≥100 GB** (within Always Free 200 GB) |
| Edge | Prefer **Caddy + public IP + DNS** (ports 80/443). Optional: Cloudflare **Named** Tunnel (not Quick Tunnel) |
| ClamAV profile | **Leave disabled** on ARM until image tag is switched to a multi-arch Debian variant (see blockers) |
| Fallback | Paid x86_64 or ARM VPS ≥8 GB RAM running the same Compose file |

---

## Blockers before deployment

### Hard blockers (do not go live with real HR/PII until cleared)

| ID | Blocker | Why it blocks | Owner action |
| -- | ------- | ------------- | ------------ |
| B1 | **ARM64 build/run not verified live** | Api/web images build on the VM; spaCy/sklearn/Tesseract/OCR not proven on Ampere in this audit | On the A1 VM: `docker compose -f docker-compose.prod.yml build` and smoke-test CV parse |
| B2 | **Permanent public hostname missing** | `DOMAIN`, `CORS_ORIGINS`, `WEB_BASE_URL` must be a stable `https://…` | Reserve DNS (custom domain or stable free DNS) pointing at OCI IP or Named Tunnel hostname |
| B3 | **Production SMTP unset** | Password reset / notifications fail without real `SMTP_*` | Configure TLS SMTP (port 587 typical); validate forgot-password email |
| B4 | **Offsite backups absent** | `scripts/backup.sh` writes only under `backups/` on the same host disk | Add cron + copy encrypted dumps off-box (OCI Object Storage Always Free, R2, or another region) |
| B5 | **OCI tenancy / Always Free capacity** | A1 shapes often return “out of host capacity”; signup usually needs a card for verification | Create Free Tier account; retry ADs; keep Always Free shapes only |
| B6 | **Secrets not generated on target host** | Placeholders rejected when `APP_ENV=production` | Run `scripts/generate-secrets.sh`, merge into `.env`, `chmod 600` |

### Soft / conditional blockers

| ID | Issue | Impact | Mitigation (ops; no Compose change in this task) |
| -- | ----- | ------ | ------------------------------------------------ |
| S1 | **`clamav/clamav:1.4` Alpine tag is effectively amd64-oriented**; multi-arch lives on Debian tags | Enabling `--profile clamav` on ARM may pull wrong arch or fail | Keep ClamAV **off** on Oracle ARM; if required later, change image to `clamav/clamav-debian:1.4` (future Compose change) — Verified (docs: ClamAV Docker tags) |
| S2 | **Floating `cgr.dev/chainguard/minio:latest` / `minio-client:latest`** | Unexpected upstream changes | Pin digests before pilot (future change) |
| S3 | **OCI dual firewall** | Opening only Security List or only iptables → site unreachable | Open **both** VCN ingress 80/443 **and** Ubuntu iptables before REJECT; persist rules |
| S4 | **Ephemeral public IP** | Stop/start can change IP → DNS breaks | Use reserved public IP if Always Free allows without charge in your tenancy, or Cloudflare Named Tunnel |
| S5 | **Always Free idle reclaim** | Low util for 7 days may reclaim VM — Verified (Oracle Always Free docs) | Light synthetic `/health` traffic; monitor; keep offsite backups |
| S6 | **No Compose memory limits** | OCR spike can OOM-kill neighbors | Keep worker `concurrency=1`; prefer full 12 GB A1; monitor `docker stats` |
| S7 | **`beat` has no healthcheck** | Silent scheduler death | Alert on missing hourly cleanup / `docker compose ps` |
| S8 | **Named Tunnel not documented in repo** | Only Quick Tunnel docs exist | Follow checklist §9; never use Quick Tunnel for permanent prod |
| S9 | **Same-disk backups ≠ DR** | Host loss destroys DB + backup together | Offsite copy required (B4) |
| S10 | **Docker not enabled on boot by default** | Reboot → stack down until manual start | `systemctl enable --now docker`; document compose restart |

### Non-blockers (confirmed OK for lift-and-shift)

- Prod Compose publishes **only** Caddy `80`/`443` — Verified (repo).  
- Postgres / Valkey / MinIO stay on internal network.  
- `CV_DOWNLOAD_VIA_API=true` keeps MinIO private.  
- Production settings reject weak JWT / placeholder S3 keys / localhost CORS — Verified (repo `config.py`).  
- Backup + restore scripts exist — Verified (repo).  
- Core prebuilt images are multi-arch (see §1).

---

## 1. ARM64 compatibility

### 1.1 Pre-built images in `docker-compose.prod.yml`

| Image | Role | linux/arm64 | Evidence |
| ----- | ---- | ----------- | -------- |
| `caddy:2-alpine` | Edge TLS/proxy | Yes (official multi-arch) | Verified (docs/common practice) |
| `pgvector/pgvector:pg16` | Postgres 16 + vector | **Yes** | Verified (docs: Docker Hub / pgvector release builds `linux/amd64,linux/arm64`) |
| `valkey/valkey:8-alpine` | Broker / cache | Yes (official multi-arch) | Verified (docs/common practice) |
| `cgr.dev/chainguard/minio:latest` | Object store | **Yes** (`x86_64 + arm64`) | Verified (docs: Chainguard image directory / Hub tags) |
| `cgr.dev/chainguard/minio-client:latest` | Bucket init / mirror | **Yes** (same family) | Assumption: client published with minio; confirm with `docker pull` on A1 |
| `clamav/clamav:1.4` (optional profile) | Virus scan | **Risky on ARM** | Verified (docs): use `clamav/clamav-debian:1.4` for arm64; Alpine `1.4` not the multi-arch path |

### 1.2 Built images (Dockerfiles)

| Build | Base | ARM expectation | Notes |
| ----- | ---- | --------------- | ----- |
| `apps/api` | `python:3.11-slim` | Base is multi-arch | Installs `tesseract-ocr`, `build-essential`, pip deps, `en_core_web_sm` |
| `apps/web` | `node:20-alpine` | Base is multi-arch | Standalone Next 14 build |

### 1.3 Native / binary Python dependencies

| Dependency | ARM64 Linux wheels | Notes |
| ---------- | ------------------ | ----- |
| `spacy` | Yes (aarch64 wheels published) | Verified (docs) |
| `en_core_web_sm` | Platform-agnostic model package | Downloaded at image build |
| `scikit-learn` | Yes (linux ARM64 wheels) | Verified (docs) |
| `psycopg[binary]` | Yes (linux ARM64) | Verified (docs) |
| `Pillow`, `pypdfium2`, etc. | Generally yes on manylinux aarch64 | Assumption — confirm during B1 build |
| Tesseract (apt) | Ubuntu aarch64 packages | Assumption — confirm `apt-get` on slim arm64 |

**Not verified live:** End-to-end `docker build` of `api`/`web` on Ampere A1. Treat **B1** as mandatory gate.

### 1.4 Pre-flight commands on the A1 VM (when you deploy)

```bash
uname -m   # expect aarch64
docker version
docker pull --platform=linux/arm64 pgvector/pgvector:pg16
docker pull --platform=linux/arm64 cgr.dev/chainguard/minio:latest
docker pull --platform=linux/arm64 caddy:2-alpine
docker pull --platform=linux/arm64 valkey/valkey:8-alpine
docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml up -d
docker compose -f docker-compose.prod.yml ps
```

---

## 2. Expected RAM, CPU, and disk usage

Figures are **Assumptions** derived from service roles + repo sizing choices (worker `concurrency=1` for ~8 GB hosts). Validate with `docker stats` after first boot.

### 2.1 RAM (Oracle A1 = 12 GB total)

| Component | Idle RSS (approx.) | Peak notes |
| --------- | ------------------ | ---------- |
| OS + Docker + containerd | 0.5–0.9 GB | |
| `postgres` | 0.25–0.5 GB | Grows with shared_buffers / cache |
| `valkey` | 0.03–0.08 GB | AOF small |
| `minio` | 0.1–0.25 GB | |
| `api` (uvicorn + spaCy) | 0.4–0.9 GB | Higher after first NLP use |
| `worker` (Celery, conc=1) | 0.4–0.8 GB idle | **1.0–2.0 GB** during OCR/PDF |
| `beat` | 0.1–0.25 GB | |
| `web` (Next standalone) | 0.1–0.25 GB | |
| `caddy` | 0.02–0.05 GB | |
| **Total idle** | **~2.5–4.5 GB** | |
| **Total peak (CV OCR)** | **~5–8 GB** | Fits 12 GB with headroom |
| ClamAV (if enabled) | +0.5–1.5 GB | Avoid on first ARM deploy |

**CPU:** 2 OCPU shared. Expect CPU saturation during OCR/parse; acceptable for a small internal HR team. Do not raise Celery concurrency on A1 without measuring.

### 2.2 Disk

| Item | Estimate |
| ---- | -------- |
| Ubuntu + Docker packages | 4–8 GB |
| Container images (api heavy) | 4–8 GB compressed/uncompressed layers combined |
| `postgres_data` empty → small org | 0.1–2 GB early |
| `minio_data` (CVs) | Dominated by uploads (plan **20–50+ GB** growth) |
| `valkey_data` / `caddy_data` | &lt;1 GB |
| Local `backups/nightly` | Mirror of DB + CVs × retention days |
| **Recommended boot volume** | **100 GB** (comfortable within Always Free **200 GB** block quota) |

Leave **ClamAV virus DB** off the critical path for day-one Oracle.

---

## 3. `docker-compose.prod.yml` production-readiness audit

### Strengths — Verified (repo)

- `restart: unless-stopped` on long-running services  
- Healthchecks on postgres, valkey, minio, api, worker, web  
- `depends_on` with healthy/completed conditions for api family  
- Only Caddy publishes host ports  
- Worker concurrency capped at 1  
- Proxy headers enabled on uvicorn  
- Named volumes for postgres, valkey, minio, caddy  
- Optional ClamAV behind Compose profile (off by default)

### Gaps (do not modify now; track for later)

| Gap | Severity | Notes |
| --- | -------- | ----- |
| No `deploy.resources.limits` | Medium | OOM risk under OCR |
| `beat` no healthcheck | Medium | |
| Image tags not pinned by digest | Medium | Especially Chainguard `:latest` |
| No logging driver / rotation config | Low | Use journald + `docker logs` limits on host |
| No built-in backup sidecar | Medium | Rely on host cron |
| `minio-init` uses secrets in `MC_HOST_local` env | Low | Internal network only; still visible to inspect |
| ClamAV image arch mismatch on ARM | High **if enabled** | Soft blocker S1 |

**Verdict:** Compose is **acceptable for single-VM production** as written, provided host RAM ≥8 GB (12 GB preferred) and ClamAV stays off on ARM until retagged.

---

## 4. Persistent volumes and database recovery

### 4.1 Volumes — Verified (repo)

| Volume | Mount | Survives `compose down`? | Survives `down -v`? |
| ------ | ----- | ------------------------ | ------------------- |
| `postgres_data` | `/var/lib/postgresql/data` | Yes | **No — data loss** |
| `valkey_data` | `/data` (AOF) | Yes | No |
| `minio_data` | `/data` | Yes | No |
| `caddy_data` | ACME certs | Yes | No (certs re-issued) |
| `caddy_config` | Caddy config state | Yes | No |

**Never** run `docker compose down -v` on production.

### 4.2 Recovery paths

| Scenario | Recovery |
| -------- | -------- |
| Container crash | Docker restart policy + healthcheck recreate |
| Host reboot | Enable Docker on boot; `compose up -d` (document in runbook) |
| Corrupt DB | `scripts/restore.sh <stamp>` from backup (interactive `RESTORE`) |
| Lost MinIO objects | Restore script mirrors `cvs/` back into bucket |
| Lost entire VM | Rebuild VM → restore latest **offsite** encrypted backup |

### 4.3 Restore script notes — Verified (repo)

- Stops `worker`/`beat`, `dropdb`/`createdb`, `pg_restore`, MinIO mirror overwrite, restarts workers.  
- Supports `db.dump.enc` / `cvs.tar.enc` with `BACKUP_ENCRYPTION_KEY`.  
- Destructive; requires typed confirmation.  
- **Assumption:** After restore, re-check alembic head if schema drifted between backup and code version.

---

## 5. `scripts/backup.sh` and offsite requirements

### 5.1 What the script does — Verified (repo)

1. `pg_dump -Fc` → `backups/nightly/<stamp>/db.dump`  
2. `mc mirror` MinIO bucket → `cvs/`  
3. Writes `MANIFEST.txt` (sizes/counts, no PII fields)  
4. Optional AES-256-CBC encryption → removes plaintext  
5. Deletes stamp dirs older than `BACKUP_RETENTION_DAYS` (default 14)

### 5.2 Gaps vs production DR

| Requirement | Status |
| ----------- | ------ |
| Local consistency backup | Implemented |
| Scheduled execution | **Not** installed by Compose — need host cron/systemd timer |
| Offsite copy | **Missing** — same disk as live volumes |
| Backup monitoring / failure alerts | Missing |
| Encryption for off-box | Supported via `BACKUP_ENCRYPTION_KEY` — **enable before offsite** |

### 5.3 Offsite backup requirements (minimum)

1. Set `BACKUP_ENCRYPTION_KEY` (≥32 chars) in server `.env`.  
2. Cron example (from existing docs):

   ```cron
   15 2 * * * cd /opt/hr-portal && ./scripts/backup.sh >>/var/log/hr-portal-backup.log 2>&1
   ```

3. After each successful backup, copy `*.enc` + `MANIFEST.txt` to **one** of:
   - OCI Object Storage (Always Free ~20 GB — Verified (docs))  
   - Cloudflare R2 free tier  
   - Another cloud/region or encrypted external drive  
4. Quarterly restore drill on a non-prod stack.  
5. Retain offsite copies longer than local 14-day pruning if policy requires.

**B4 remains a hard blocker** until offsite copy is automated and tested.

---

## 6. Caddy and Cloudflare Named Tunnel

### 6.1 Caddy (default production path) — Verified (repo)

| Item | Detail |
| ---- | ------ |
| Config | `Caddyfile` — HTTPS for `{$DOMAIN}`, HSTS, security headers |
| Routes | `/api/v1/*` + `/health` → `api:8000`; else → `web:3000` |
| ACME | Needs public DNS to this host and ports **80/443** reachable |
| Env | `DOMAIN` (required), `ACME_EMAIL` (optional but recommended) |
| Tunnel variant | `Caddyfile.tunnel` = HTTP `:80` only — for Quick Tunnel / origin behind another TLS terminator |

**Oracle direct HTTPS checklist:** Security List + iptables allow 80/443; `A`/`AAAA` record → public IP; `CADDYFILE=Caddyfile`.

### 6.2 Cloudflare Named Tunnel (optional permanent URL)

Repo today documents **Quick Tunnel only** (`docs/CLOUDFLARE-TUNNEL-SETUP.md`) — **not** suitable for permanent production.

Named Tunnel readiness (ops plan; no code change):

| Step | Requirement |
| ---- | ----------- |
| Cloudflare account | Free plan OK |
| Domain | Must be on Cloudflare DNS — Verified (docs) |
| Install | `cloudflared` on the Ubuntu ARM VM (aarch64 package) |
| Service | systemd unit so tunnel survives logout/reboot |
| Origin | Prefer `http://127.0.0.1:80` with `Caddyfile.tunnel` **or** still use full Caddy TLS behind Cloudflare (avoid Flexible SSL) |
| App env | `CORS_ORIGINS` / `WEB_BASE_URL` = `https://your.stable.hostname` |
| Firewall | With Named Tunnel, inbound 80/443 can stay closed; still allow SSH; outbound 7844 to Cloudflare |

**Do not** use `*.trycloudflare.com` Quick Tunnel for permanent URL or real candidate PII.

### 6.3 Comparison

| Mode | Permanent URL | Open 80/443 on OCI | Mac dependency | Recommendation |
| ---- | ------------- | ------------------ | -------------- | -------------- |
| Caddy + public IP + DNS | Yes | Yes | No | **Default for Oracle** |
| Named Tunnel + domain | Yes | Optional | No | Good if you want closed inbound ports |
| Quick Tunnel | No | No | N/A | **Forbidden for prod** |

---

## 7. Environment variables and secrets

### 7.1 Handling — Verified (repo)

| Control | Status |
| ------- | ------ |
| `.env` gitignored | Yes |
| `backups/` gitignored (includes `prod-secrets.env`) | Yes |
| `scripts/generate-secrets.sh` writes mode `600` | Yes |
| Production validators for JWT / S3 / CORS | Yes |
| `COOKIE_SECURE` forced in production | Yes |

### 7.2 Must-set on Oracle before `up`

| Variable | Requirement |
| -------- | ----------- |
| `DOMAIN` | Public hostname |
| `CORS_ORIGINS` / `WEB_BASE_URL` | `https://$DOMAIN` exactly |
| `APP_ENV=production` | |
| `POSTGRES_PASSWORD`, `JWT_SECRET`, MinIO/S3 keys | From generate-secrets |
| `SMTP_*` + `SMTP_USE_TLS=true` | Real provider |
| `TRUST_PROXY_HEADERS=true` | Behind Caddy / Cloudflare |
| `CV_DOWNLOAD_VIA_API=true` | Keep MinIO private |
| `CADDYFILE` | `Caddyfile` (direct TLS) or `Caddyfile.tunnel` (Named Tunnel HTTP origin) |
| `BACKUP_ENCRYPTION_KEY` | Required before offsite |

### 7.3 Gaps

- Secrets live as a file on disk (acceptable for single VM; protect with `chmod 600` and restricted SSH).  
- No automatic rotation.  
- Compose interpolates DB password into `DATABASE_URL` — ensure `.env` is not world-readable.  
- Do not print secrets in shell history or CI logs.

---

## 8. Security gaps, exposed ports, firewall

### 8.1 Published ports — Verified (repo)

| Port | Published in prod Compose? | Purpose |
| ---- | -------------------------- | ------- |
| 80 | Yes (Caddy) | HTTP / ACME |
| 443 | Yes (Caddy) | HTTPS |
| 5432 / 6379 / 9000 / 9001 / 8000 / 3000 | **No** | Must remain unpublished |

### 8.2 OCI firewall requirements

**Layer 1 — VCN Security List / NSG (stateful ingress)**

| Source | Protocol | Dest ports |
| ------ | -------- | ---------- |
| Your admin IP `/32` (prefer) or controlled CIDR | TCP | 22 |
| `0.0.0.0/0` (if public HTTPS) | TCP | 80, 443 |

**Layer 2 — Ubuntu host iptables** (OCI Ubuntu images often REJECT all except SSH)

Insert ACCEPT for 80/443 **before** the final REJECT; persist with `netfilter-persistent` — Verified (docs: common OCI Ubuntu behavior).

**If using Named Tunnel only:** keep 80/443 closed; allow outbound HTTPS and Cloudflare tunnel ports.

### 8.3 Remaining security gaps

| Gap | Severity |
| --- | -------- |
| Public internet exposure of an HR PII system | High — require org approval, MFA on SSH, fail2ban optional |
| No WAF by default | Medium — Cloudflare proxy optional |
| ClamAV off | Medium — policy-dependent |
| Single-VM SPOF | Medium — mitigate with offsite backups |
| Rate limits present but depend on correct `TRUST_PROXY_HEADERS` | Medium |
| Admin accounts created manually — force strong passwords | Medium |

Follow [SECURITY-CHECKLIST.md](./SECURITY-CHECKLIST.md) for application-level controls.

---

## 9. Oracle Cloud Ubuntu ARM64 deployment checklist

*Planning checklist only — do not execute as part of this readiness task.*

### A. Account and capacity

- [ ] Create/verify OCI Free Tier tenancy (card for verification likely)  
- [ ] Choose home region carefully (Always Free locked to home region)  
- [ ] Confirm Always Free Ampere A1 quota: **2 OCPU / 12 GB**  
- [ ] Create VCN with public subnet + Internet Gateway  
- [ ] Launch `VM.Standard.A1.Flex`, Ubuntu aarch64, **2 OCPU / 12 GB**, boot **≥100 GB**  
- [ ] Attach public IPv4; prefer reserved IP if available without leaving Always Free  
- [ ] SSH as `ubuntu` with key auth only  

### B. Host hardening

- [ ] `apt update && apt upgrade`  
- [ ] Install Docker Engine + Compose plugin (official Docker docs for Ubuntu)  
- [ ] `sudo systemctl enable --now docker`  
- [ ] Add `ubuntu` to `docker` group (re-login)  
- [ ] Security List: 22 (restricted), 80, 443  
- [ ] iptables: ACCEPT 80/443 before REJECT; `netfilter-persistent save`  
- [ ] Optional: unattended-upgrades, fail2ban  

### C. Application bring-up

- [ ] Clone repo to `/opt/hr-portal` (or similar)  
- [ ] `cp .env.production.example .env`  
- [ ] `./scripts/generate-secrets.sh` → merge into `.env`  
- [ ] Set `DOMAIN`, CORS, WEB_BASE_URL, SMTP, `APP_ENV=production`, `TRUST_PROXY_HEADERS=true`  
- [ ] Point DNS A record at public IP (or configure Named Tunnel)  
- [ ] `docker compose -f docker-compose.prod.yml up -d --build`  
- [ ] Wait for healthy `api`, `web`, `caddy`, `worker`  
- [ ] `alembic upgrade head`  
- [ ] `python -m app.cli.init_admin` (super_admin + hr_admin)  
- [ ] `python -m app.cli.reference_data`  
- [ ] **Do not** enable `--profile clamav` on ARM until image fixed  

### D. Verification

- [ ] `curl -fsS https://$DOMAIN/health`  
- [ ] Login, create job, upload CV, confirm worker completes parse  
- [ ] CV download via API works  
- [ ] `./scripts/backup.sh` produces MANIFEST; enable encryption  
- [ ] Copy encrypted backup offsite once  
- [ ] Reboot VM; confirm Docker + stack return (fix runbook)  
- [ ] `docker stats` peak RAM under OCR &lt; ~10 GB  

### E. Ongoing

- [ ] Nightly cron backup + offsite sync  
- [ ] External uptime check on `/health` (helps idle-reclaim optics too)  
- [ ] Disk usage alerts  
- [ ] Document rebuild RTO/RPO  

---

## 10. VPS migration fallback

Use when Oracle capacity fails, idle reclaim is unacceptable, or ARM build blockers persist.

### 10.1 Target

| Spec | Minimum | Preferred |
| ---- | ------- | --------- |
| Arch | x86_64 or ARM64 | Match verified images |
| vCPU | 2 | 2–4 |
| RAM | **8 GB** | 8–16 GB |
| Disk | 80 GB SSD | 100–160 GB |
| Region | Near users (India latency) | |
| Cost band | ~₹450–1,000/month | Assumption — verify quotes |

### 10.2 Migration steps (Compose unchanged)

1. Provision VPS; install Docker; open 80/443 (+ SSH).  
2. Copy project tree **or** git clone; copy `.env` via secure channel (`scp`).  
3. **Do not** commit `.env`.  
4. On Oracle (source), run encrypted backup; transfer `*.enc` to VPS.  
5. On VPS: `compose up -d --build` → migrate → restore from stamp **or** rsync Docker volumes if cutover window allows (advanced).  
6. Lower DNS TTL beforehand; switch A record to new IP (or re-point Named Tunnel).  
7. Verify health, login, CV round-trip, backup cron.  
8. Decommission Oracle volumes only after offsite backup verified.

### 10.3 Volume move options

| Method | Complexity | Downtime |
| ------ | ---------- | -------- |
| Logical restore (`restore.sh`) | Low | Medium (maintenance window) |
| `docker run` + tar of named volumes | Medium | Medium |
| Fresh empty + import dump only | Low | Loses CVs unless MinIO mirrored |

Prefer **encrypted backup restore** for simplicity and consistency.

### 10.4 When to choose VPS over Oracle

- Repeated “out of host capacity”  
- Need guaranteed no idle reclaim  
- Prefer India-local latency / INR billing / UPI  
- Want x86_64 to avoid any ARM wheel edge cases  
- ClamAV required immediately with current Compose image tag  

---

## 11. Readiness verdict

| Question | Answer |
| -------- | ------ |
| Is Compose lift-and-shift compatible with Oracle A1? | **Yes**, with ARM caveats |
| Is the repo ready to deploy *today* without further human setup? | **No** — hard blockers B1–B6 |
| Safe for real candidate PII on Oracle after blockers cleared? | **Conditionally yes** after hostname, SMTP, offsite backups, ARM smoke test, and security checklist sign-off |
| ClamAV on Oracle ARM with current Compose? | **No** — leave profile off |
| Quick Tunnel for permanent Oracle hosting? | **No** |

**Status label:** **READY FOR ORACLE PILOT PREP** (docs + architecture).  
**Not yet:** READY FOR PRODUCTION PILOT (blocked on B1–B6).

---

## Appendix — Quick reference commands (future use)

```bash
# Secrets
cp .env.production.example .env
chmod +x scripts/generate-secrets.sh && ./scripts/generate-secrets.sh
# merge backups/prod-secrets.env into .env; chmod 600 .env

# Stack
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml exec api alembic upgrade head
docker compose -f docker-compose.prod.yml exec api python -m app.cli.init_admin
docker compose -f docker-compose.prod.yml exec api python -m app.cli.reference_data

# Backup / restore
./scripts/backup.sh
./scripts/restore.sh YYYYMMDD-HHMMSS
```

## Related docs

- [PRODUCTION_HOSTING_AUDIT.md](./PRODUCTION_HOSTING_AUDIT.md)  
- [DEPLOY.md](./DEPLOY.md)  
- [PRODUCTION-DEPLOYMENT.md](./PRODUCTION-DEPLOYMENT.md)  
- [BACKUP-RESTORE.md](./BACKUP-RESTORE.md)  
- [SECURITY-CHECKLIST.md](./SECURITY-CHECKLIST.md)  
- [CLOUDFLARE-TUNNEL-SETUP.md](./CLOUDFLARE-TUNNEL-SETUP.md) (Quick Tunnel only — not for permanent prod)

*End of readiness document.*
