# Oracle Cloud Always Free — Production Deployment Guide

**Project:** JD Portal (ATS)  
**Audience:** You (operator) + future you  
**Date:** 2026-12-01  
**Based on:** [PRODUCTION_HOSTING_AUDIT.md](./PRODUCTION_HOSTING_AUDIT.md), [ORACLE_DEPLOYMENT_READINESS.md](./ORACLE_DEPLOYMENT_READINESS.md)

## How to use this document

| Section type | Meaning |
| ------------ | ------- |
| **PREP** | Planning / checklist. Safe to read now. No cloud or VM action required. |
| **MANUAL** | Commands **you** run after approving. This guide does **not** run them. |
| **GATE** | Stop and verify before continuing. |

**This session did not deploy anything, create Oracle resources, or change Compose/application code.**

**Target stack**

- Oracle Always Free Ampere A1: **2 OCPU / 12 GB RAM**
- Ubuntu **22.04 or 24.04 aarch64**
- Boot volume **≥ 100 GB** (Always Free block limit: **200 GB** total — Verified (docs))
- Unchanged `docker-compose.prod.yml`
- Permanent HTTPS URL via **Cloudflare Named Tunnel** *or* **public IP + DNS**
- Target invoice: **₹0/month** if you stay inside Always Free + Cloudflare Free

**Forbidden for permanent production:** Cloudflare Quick Tunnel (`*.trycloudflare.com`), Mac Mini as origin, exposing Postgres/Valkey/MinIO ports.

---

# Deployment readiness verdict (summary)

| Item | Status |
| ---- | ------ |
| Architecture fit for single A1 VM | **Yes** (Compose lift-and-shift) |
| Docs / commands prepared | **Yes** (this guide) |
| ARM64 builds proven on Ampere | **Not verified live** — mandatory GATE |
| Ready for real candidate PII | **No** until blockers below are cleared |
| Infra changes by agent | **None** — waiting for your approval |

---

# Remaining blockers

### Hard blockers

| ID | Blocker | Clear when |
| -- | ------- | ---------- |
| B1 | ARM64 `api`/`web` build + CV OCR not proven on Ampere | Successful `compose build` + CV parse on the VM |
| B2 | Permanent hostname not chosen / DNS not pointed | Stable `https://…` in `DOMAIN`, `CORS_ORIGINS`, `WEB_BASE_URL` |
| B3 | Production SMTP not configured | Password-reset email received |
| B4 | Offsite encrypted backups not automated | Cron + off-box copy of `*.enc` tested |
| B5 | OCI Always Free A1 VM not provisioned / capacity unknown | Instance running; `uname -m` → `aarch64` |
| B6 | Production secrets not generated on target host | `generate-secrets.sh` merged; placeholders gone |

### Soft blockers (do not ignore)

| ID | Issue | Action |
| -- | ----- | ------ |
| S1 | ClamAV Alpine image risky on ARM | Keep `--profile clamav` **off** |
| S3 | OCI needs Security List **and** iptables | Open both for Path A (public IP) |
| S4 | Ephemeral public IP can change | Prefer reserved public IP **attached** to VNIC, or Named Tunnel |
| S5 | Idle Always Free reclaim risk | Uptime ping + offsite backups |
| S10 | Docker must enable on boot | `systemctl enable --now docker` |

---

# Exact first command you should execute

After you approve and the VM exists with SSH access:

```bash
ssh -i /path/to/your-oci-key ubuntu@YOUR_PUBLIC_OR_BASTION_IP
```

Replace the key path and IP. **Do not run this until you have created the VM and approved proceeding.**

If the VM does **not** exist yet, the first action is **console-only PREP** (Phase 1 §A), not SSH.

---

# Expected cost

| Item | Expected monthly cost | Confidence |
| ---- | --------------------- | ---------- |
| Ampere A1 2 OCPU / 12 GB Always Free | **₹0** | Verified (Oracle Always Free docs) if within quotas |
| Boot volume ≤ 200 GB Always Free block | **₹0** | Verified (docs); keep total block ≤ 200 GB |
| Ephemeral public IPv4 on VNIC | **₹0** | Verified (docs / Always Free networking) |
| Reserved public IPv4 **while attached** | **Typically ₹0** on Free Tier | Community/docs consensus; **confirm in your tenancy Cost Analysis**; delete **unattached** reserved IPs (may bill) |
| Outbound data transfer | **₹0** within Always Free egress allotment (~10 TB/mo commonly cited) | Verify Limits/Quotas in console |
| Cloudflare Free (DNS / Named Tunnel) | **₹0** | Verified (Cloudflare Tunnel free on Free plan) |
| Domain name (if not already owned) | **Not ₹0** — registrar fee (often ₹300–1,200+/year) | Assumption — shop your registrar |
| SMTP free tier | **₹0** within provider limits | Verify Brevo/SendGrid/etc. quotas |
| Accidental non–Always Free shape / extra disk / unattached reserved IP / PAYG Autoscale | **Can be > ₹0** | **Budget alerts required** |

**Honest ₹0/month claim:** Achievable for **compute + storage + tunnel** if Always Free capacity works **and** you already own a domain (or use a free DNS name that Cloudflare can manage). A newly purchased domain is usually the only recurring non-zero item.

---

# Risks requiring your approval

Approve explicitly before any of the following:

1. **Creating an OCI Free Tier account** (usually requires payment-method verification; not the same as “will be charged,” but card is on file).  
2. **Launching an Ampere A1 VM** (capacity may fail; home region is permanent).  
3. **Opening TCP 80/443 to `0.0.0.0/0`** (public internet exposure of an HR system with PII).  
4. **Processing real candidate PII** on a public hostname (company security/legal approval).  
5. **Storing encrypted backups offsite** (another cloud / R2 / Object Storage).  
6. **Purchasing or transferring a domain** to Cloudflare.  
7. **Fallback paid VPS** if Oracle capacity fails (~₹450–1,000/month typical — Assumption).

**Agent will wait for your approval before any infrastructure or configuration changes.**

---

# Phase 1 — Deployment preparation (PREP)

## A. Oracle VM requirements (PREP)

| Requirement | Value |
| ----------- | ----- |
| Shape | `VM.Standard.A1.Flex` |
| OCPU / RAM | **2 / 12 GB** (use full Always Free Ampere allotment on one VM) |
| Image | Canonical Ubuntu **22.04 or 24.04** — **aarch64** (not Minimal if you want easier apt tooling) |
| Boot volume | **≥ 100 GB** (do not exceed **200 GB** total Always Free block across tenancy) |
| Network | Public subnet + Internet Gateway |
| SSH | Key-based; user `ubuntu` |
| Region | **Home region only** for Always Free compute |

**Console PREP checklist (you click; agent does not):**

1. Sign up / open OCI → confirm Always Free labels.  
2. Networking → VCN (default OK) → Security List / NSG ready for later rules.  
3. Compute → Create instance → Ampere → Ubuntu aarch64 → 2 OCPU / 12 GB → 100 GB boot.  
4. Assign public IP.  
5. Save SSH private key offline (not in git).

**GATE:** Instance state = Running; note public IP.

## B. ARM64 compatibility (PREP — not proven live)

| Component | Expected ARM64 | Live proof |
| --------- | -------------- | ---------- |
| `pgvector/pgvector:pg16` | Yes | Pull on VM |
| `valkey/valkey:8-alpine` | Yes | Pull on VM |
| `caddy:2-alpine` | Yes | Pull on VM |
| `cgr.dev/chainguard/minio:latest` (+ client) | Yes | Pull on VM |
| `apps/api` Dockerfile (`python:3.11-slim` + spaCy/Tesseract) | Expected | **`compose build` GATE** |
| `apps/web` Dockerfile (`node:20-alpine`) | Expected | **`compose build` GATE** |
| `clamav/clamav:1.4` profile | Risky | **Leave disabled** |

Do **not** assume builds succeed until Phase 2 GATE passes.

## C. Production Compose (PREP)

Use **unchanged** `docker-compose.prod.yml`:

- Only Caddy publishes `80`/`443`.  
- Volumes: `postgres_data`, `valkey_data`, `minio_data`, `caddy_data`, `caddy_config`.  
- Services: `caddy`, `postgres`, `valkey`, `minio`, `minio-init`, `api`, `worker`, `beat`, `web`.  
- Worker concurrency = 1.  
- **Do not** add host ports for 5432/6379/9000/9001.  
- **Do not** enable ClamAV profile on day one.

## D. Environment and secrets (PREP)

Source template: `.env.production.example` → server `.env` (gitignored).

Must be strong / non-placeholder before `APP_ENV=production`:

- `JWT_SECRET` (≥32 chars)  
- `POSTGRES_PASSWORD`  
- `MINIO_ROOT_*` / `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY`  
- `DOMAIN`, `CORS_ORIGINS`, `WEB_BASE_URL` (https, no localhost, no `*`)  
- `SMTP_*` with `SMTP_USE_TLS=true`  
- `TRUST_PROXY_HEADERS=true`  
- `CV_DOWNLOAD_VIA_API=true`  
- `BACKUP_ENCRYPTION_KEY` (≥32) before offsite backups  

Generate via `scripts/generate-secrets.sh` **on the VM** (writes `backups/prod-secrets.env` mode 600). **Never paste secrets into chat or commit them.**

## E–H. Persistence and workers (PREP)

| Data | Mechanism |
| ---- | --------- |
| PostgreSQL | Volume `postgres_data` + Alembic migrations |
| MinIO CVs | Volume `minio_data`; downloads via API |
| Valkey | AOF + volume `valkey_data` (sessions/rate limits/broker) |
| Celery worker | Continuous process; CV parse queue |
| Celery beat | Hourly orphan/draft cleanup |

**Never** `docker compose down -v` on production.

## I. Caddy (PREP)

| Path | `CADDYFILE` | TLS |
| ---- | ----------- | --- |
| Public IP + Let’s Encrypt | `Caddyfile` | Caddy obtains certs; needs 80/443 open |
| Named Tunnel origin | `Caddyfile.tunnel` | Cloudflare terminates HTTPS; Caddy HTTP `:80` same-origin routes |

Both preserve `/api/v1/*` → api and `/*` → web → **first-party refresh cookies**.

## J. Firewall and network (PREP)

**Path A — Public IP + DNS**

1. VCN Security List/NSG: TCP **22** (prefer your IP `/32`), TCP **80**, TCP **443** from `0.0.0.0/0`.  
2. Ubuntu iptables: ACCEPT 80/443 **before** final REJECT; persist.

**Path B — Named Tunnel**

1. Keep 80/443 **closed** at VCN (optional hardening).  
2. SSH only (restricted source).  
3. Outbound HTTPS + Cloudflare tunnel (cloudflared opens outbound).

Postgres/Valkey/MinIO: **no** public exposure in either path.

---

# Phase 2 — Deployment commands (MANUAL)

Placeholders: `YOUR_IP`, `YOUR_KEY`, `YOUR_DOMAIN`, `/opt/hr-portal`.

## 2.1 Connect over SSH (MANUAL)

```bash
ssh -i YOUR_KEY ubuntu@YOUR_IP
```

**Expected:** Shell prompt `ubuntu@…`.

```bash
uname -m
# Expected: aarch64
```

## 2.2 Update Ubuntu (MANUAL)

```bash
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y
sudo apt-get install -y ca-certificates curl gnupg git openssl
```

## 2.3 Install Docker Engine + Compose plugin (MANUAL)

Follow current Docker docs for Ubuntu. Example (verify URLs at docs.docker.com if apt repo layout changes):

```bash
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg

echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo \"$VERSION_CODENAME\") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

```bash
docker --version
docker compose version
# Expected: version numbers printed (Compose v2 plugin)
```

## 2.4 Enable Docker on boot (MANUAL)

```bash
sudo systemctl enable --now docker
sudo usermod -aG docker ubuntu
```

**GATE:** Log out and SSH back in, then:

```bash
docker ps
# Expected: empty list or running containers; no permission error
```

## 2.5 Configure firewall (MANUAL)

### Path A (public HTTPS via Caddy) — VCN console + host

**Console:** Add stateful ingress TCP 80 and 443.

**Host:**

```bash
sudo iptables -L INPUT -n --line-numbers
# Note the line number of the final REJECT rule (often near the end).
```

Insert **before** that REJECT (adjust `N` to the REJECT line number):

```bash
sudo iptables -I INPUT N -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT N -p tcp --dport 443 -j ACCEPT
sudo apt-get install -y iptables-persistent
sudo netfilter-persistent save
```

### Path B (Named Tunnel)

Skip opening 80/443; restrict SSH. Proceed to Phase 3 for cloudflared.

## 2.6 Obtain the repository (MANUAL)

**Option Git (preferred if repo is private-accessible):**

```bash
sudo mkdir -p /opt/hr-portal
sudo chown ubuntu:ubuntu /opt/hr-portal
cd /opt/hr-portal
git clone YOUR_GIT_URL .
# or: git clone YOUR_GIT_URL hr-portal && cd hr-portal
```

**Option scp from your laptop:**

```bash
# On laptop (example) — exclude .env and backups:
rsync -avz -e "ssh -i YOUR_KEY" \
  --exclude '.env' --exclude 'backups/' --exclude 'node_modules/' --exclude '.git/' \
  /path/to/JD_Portal-main/ ubuntu@YOUR_IP:/opt/hr-portal/
```

```bash
cd /opt/hr-portal
ls docker-compose.prod.yml apps/api apps/web
# Expected: files present
```

## 2.7 Generate production secrets (MANUAL)

```bash
cd /opt/hr-portal
cp .env.production.example .env
chmod +x scripts/generate-secrets.sh
./scripts/generate-secrets.sh
# Expected: Wrote secret placeholders to backups/prod-secrets.env (mode 600).
ls -l backups/prod-secrets.env
# Expected: -rw------- …
```

Merge into `.env` **without echoing secrets**:

```bash
# Review with an editor; do not `cat` secrets into logs/chat.
nano .env
# Paste/replace POSTGRES_PASSWORD, MINIO_*, S3_* keys, JWT_SECRET from backups/prod-secrets.env
chmod 600 .env
```

Also set (examples — use **your** real hostname):

```bash
# Inside .env (illustrative values only):
# DOMAIN=portal.yourdomain.com
# ACME_EMAIL=you@yourdomain.com
# CORS_ORIGINS=https://portal.yourdomain.com
# WEB_BASE_URL=https://portal.yourdomain.com
# APP_ENV=production
# TRUST_PROXY_HEADERS=true
# CV_DOWNLOAD_VIA_API=true
# CADDYFILE=Caddyfile          # Path A
# # CADDYFILE=Caddyfile.tunnel # Path B Named Tunnel
# SMTP_HOST=...
# SMTP_PORT=587
# SMTP_USE_TLS=true
# BACKUP_ENCRYPTION_KEY=...    # openssl rand -base64 48
```

## 2.8 Configure `.env` sanity checks (MANUAL)

```bash
cd /opt/hr-portal
grep -E '^(APP_ENV|DOMAIN|CORS_ORIGINS|WEB_BASE_URL|CADDYFILE|CV_DOWNLOAD_VIA_API|TRUST_PROXY_HEADERS|SMTP_USE_TLS)=' .env
# Expected: production, https URLs matching DOMAIN, CADDYFILE set, flags true as planned
# Do NOT grep JWT_SECRET or passwords into the terminal scrollback if avoidable
```

## 2.9 Pull base images + build ARM64 app images (MANUAL)

```bash
cd /opt/hr-portal
docker pull --platform=linux/arm64 pgvector/pgvector:pg16
docker pull --platform=linux/arm64 valkey/valkey:8-alpine
docker pull --platform=linux/arm64 caddy:2-alpine
docker pull --platform=linux/arm64 cgr.dev/chainguard/minio:latest
docker pull --platform=linux/arm64 cgr.dev/chainguard/minio-client:latest
```

**Expected:** Each pull completes for `linux/arm64` (or multi-arch resolving to arm64).

```bash
docker compose -f docker-compose.prod.yml build
```

**Expected:** `api` and `web` build succeed.  
**If build fails:** Stop. Capture error. Do **not** proceed to PII. Consider x86 VPS fallback ([ORACLE_DEPLOYMENT_READINESS.md](./ORACLE_DEPLOYMENT_READINESS.md) §10).

**GATE B1 (build):** Build exit code 0.

## 2.10 Start production services (MANUAL)

**Path A:**

```bash
cd /opt/hr-portal
docker compose -f docker-compose.prod.yml up -d
```

**Path B (tunnel origin):** ensure `.env` has `CADDYFILE=Caddyfile.tunnel`, then same `up -d`.

```bash
docker compose -f docker-compose.prod.yml exec api alembic upgrade head
docker compose -f docker-compose.prod.yml exec api python -m app.cli.init_admin
docker compose -f docker-compose.prod.yml exec api python -m app.cli.reference_data
```

## 2.11 Check container health (MANUAL)

```bash
docker compose -f docker-compose.prod.yml ps
```

**Expected:** `api`, `web`, `caddy`, `postgres`, `valkey`, `minio`, `worker` healthy or running; `beat` running; `minio-init` exited 0.

```bash
docker compose -f docker-compose.prod.yml logs --tail=80 api worker web caddy
docker stats --no-stream
# Expected: total memory well under 12 GB idle
```

## 2.12 Verify connectivity (MANUAL)

```bash
# From the VM:
curl -fsS http://127.0.0.1/health
# Expected: JSON health payload (not connection refused)

docker compose -f docker-compose.prod.yml exec postgres \
  sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
# Expected: accepting connections

docker compose -f docker-compose.prod.yml exec valkey redis-cli ping
# Expected: PONG
```

After DNS/Tunnel (Phase 3):

```bash
curl -fsSI "https://YOUR_DOMAIN/login"
curl -fsS "https://YOUR_DOMAIN/health"
```

---

# Phase 3 — Permanent URL (MANUAL)

## Option 1 — Cloudflare Named Tunnel (recommended when you want closed inbound 80/443)

### Prerequisites (PREP)

- Cloudflare account (Free OK)  
- Domain added to Cloudflare (nameservers updated)  
- Stack healthy on `http://127.0.0.1:80` with `Caddyfile.tunnel`  
- **No Quick Tunnel**

### Install cloudflared on Ubuntu ARM64 (MANUAL)

```bash
uname -m   # aarch64
curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64.deb -o /tmp/cloudflared-linux-arm64.deb
sudo dpkg -i /tmp/cloudflared-linux-arm64.deb
cloudflared --version
```

(Alternatively use Cloudflare’s apt repository if you prefer apt upgrades — see Cloudflare Tunnel downloads docs.)

### Create Named Tunnel (MANUAL)

```bash
cloudflared tunnel login
# Browser: authorize the domain; creates ~/.cloudflared/cert.pem

cloudflared tunnel create jd-portal
cloudflared tunnel list
# Note UUID and credentials JSON path under ~/.cloudflared/
```

### Config example (MANUAL) — same-origin via Caddy

Create `~/.cloudflared/config.yml` (replace UUID, paths, hostname):

```yaml
tunnel: TUNNEL_UUID
credentials-file: /home/ubuntu/.cloudflared/TUNNEL_UUID.json

ingress:
  - hostname: portal.yourdomain.com
    service: http://127.0.0.1:80
  - service: http_status:404
```

Route DNS:

```bash
cloudflared tunnel route dns jd-portal portal.yourdomain.com
```

**Expected:** CNAME `portal.yourdomain.com` → `<uuid>.cfargotunnel.com`.

### Run as systemd service (MANUAL)

```bash
sudo cloudflared --config /home/ubuntu/.cloudflared/config.yml service install
sudo systemctl enable --now cloudflared
sudo systemctl status cloudflared
# Expected: active (running); logs show registered connections
```

### App env for tunnel (MANUAL)

In `.env`:

```bash
CADDYFILE=Caddyfile.tunnel
DOMAIN=portal.local
CORS_ORIGINS=https://portal.yourdomain.com
WEB_BASE_URL=https://portal.yourdomain.com
TRUST_PROXY_HEADERS=true
COOKIE_SECURE=true
APP_ENV=production
```

```bash
cd /opt/hr-portal
docker compose -f docker-compose.prod.yml up -d caddy api web
```

**Why cookies still work:** Browser sees one HTTPS origin; Cloudflare → `localhost:80`; Caddy routes `/api/v1` and UI on that origin.

### Hardening with Named Tunnel

- VCN: allow SSH only (your IP).  
- Do **not** publish DB/Valkey/MinIO.  
- Cloudflare SSL/TLS mode: **Full** (origin HTTP is OK behind tunnel) — avoid misleading Flexible setups if you later put TLS on origin.

## Option 2 — Oracle public IP + DNS (alternative)

1. Prefer **reserved** public IP **attached** to the instance VNIC (confirm no charge while attached in your Cost Analysis).  
2. DNS `A` record: `portal.yourdomain.com` → that IP.  
3. `.env`: `CADDYFILE=Caddyfile`, `DOMAIN=portal.yourdomain.com`, matching CORS/WEB_BASE_URL.  
4. Open VCN + iptables 80/443.  
5. `docker compose … up -d` — Caddy obtains Let’s Encrypt certs.

```bash
curl -fsSI "https://portal.yourdomain.com/health"
# Expected: HTTP/2 200 and security headers from Caddy
```

## Comparison

| | Named Tunnel | Public IP + Caddy |
| - | ------------ | ----------------- |
| Permanent URL | Yes (your hostname) | Yes |
| Open 80/443 on OCI | Optional (can stay closed) | Required |
| Mac Mini | No | No |
| Quick Tunnel | No | No |
| Extra dependency | cloudflared systemd + Cloudflare DNS | Let’s Encrypt reachability |

---

# Phase 4 — Backups and recovery (MANUAL)

## 4.1 Automated daily local backup

```bash
cd /opt/hr-portal
# Ensure BACKUP_ENCRYPTION_KEY is set in .env (≥32 chars)
./scripts/backup.sh
# Expected: Backup complete: backups/nightly/<stamp>/
#           MANIFEST.txt; db.dump.enc + cvs.tar.enc when encryption enabled
cat backups/nightly/*/MANIFEST.txt | tail -20
```

Cron (as `ubuntu`):

```bash
crontab -e
```

Add:

```cron
15 2 * * * cd /opt/hr-portal && /usr/bin/docker compose -f docker-compose.prod.yml ps >/dev/null 2>&1 && ./scripts/backup.sh >>/var/log/hr-portal-backup.log 2>&1
```

```bash
sudo touch /var/log/hr-portal-backup.log
sudo chown ubuntu:ubuntu /var/log/hr-portal-backup.log
```

## 4.2 Encrypted offsite copy (required — clears B4)

After each nightly backup, copy **only** encrypted artifacts off the VM. Example patterns (choose one; configure credentials yourself):

```bash
# Example: rsync to another host you control
# rsync -avz backups/nightly/LATEST/*.enc backups/nightly/LATEST/MANIFEST.txt user@offsite:/backups/jd-portal/

# Example: OCI Object Storage / R2 via your preferred CLI once configured
# Do not embed access keys in this repo or this chat.
```

Retention: keep offsite longer than local `BACKUP_RETENTION_DAYS` if policy requires.

## 4.3 PostgreSQL restore

Maintenance window. Destructive.

```bash
cd /opt/hr-portal
./scripts/restore.sh YYYYMMDD-HHMMSS
# Type: RESTORE
```

**Expected:** Workers stop; DB recreated; `pg_restore`; MinIO mirrored; workers start.

```bash
docker compose -f docker-compose.prod.yml exec api \
  python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
```

## 4.4 Uploaded-file restoration

Handled by `restore.sh` MinIO mirror from `cvs/` (or decrypted `cvs.tar.enc`). Verify a CV download in the UI after restore.

## 4.5 Docker container recovery

```bash
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml up -d
docker compose -f docker-compose.prod.yml logs --tail=100 worker
# restart: unless-stopped should revive crashed containers when Docker is running
```

## 4.6 Full VM recovery

1. Provision new Always Free (or VPS) host per Phase 2.  
2. Restore repo + `.env` via secure channel.  
3. `compose up -d --build` → `alembic upgrade head` if needed.  
4. `./scripts/restore.sh` from **offsite** encrypted stamp.  
5. Re-attach DNS or Named Tunnel credentials.  
6. Run Phase 5 checklist.

---

# Phase 5 — Production testing checklist (MANUAL)

| # | Check | Pass criteria |
| - | ----- | ------------- |
| 1 | Public URL | `https://YOUR_DOMAIN/login` loads |
| 2 | HTTPS | Valid cert; no browser warning |
| 3 | Security headers | `curl -I` shows HSTS / X-Frame-Options / etc. (Path A via Caddy; Path B via Cloudflare + Caddy) |
| 4 | Health | `GET /health` 200 |
| 5 | Login | super_admin / hr_admin succeed |
| 6 | Refresh cookie | Stay logged in across reload (Secure, same-site) |
| 7 | Password reset | Email arrives; link works over HTTPS |
| 8 | Job create | Job appears in list |
| 9 | Candidate + CV upload | Status leaves pending; worker logs show success |
| 10 | CV download/preview | Via API path; MinIO not public |
| 11 | Search / filters | Returns expected rows |
| 12 | Background tasks | `docker compose exec worker celery … inspect ping` or UI reprocess |
| 13 | Beat | After >1h, orphan/draft cleanup ran (or logs show schedule) |
| 14 | DB persistence | `compose restart` (not `-v`); data remains |
| 15 | File persistence | CV still downloadable after restart |
| 16 | Reboot recovery | `sudo reboot`; after SSH back, `docker ps` shows stack; site up |
| 17 | Ports closed | From laptop: `nc -vz YOUR_IP 5432` / `6379` / `9000` fail |
| 18 | Backup | Nightly stamp + offsite copy exists |
| 19 | No Quick Tunnel | Hostname is **not** `trycloudflare.com` |
| 20 | RAM | `docker stats` during OCR stays safe under 12 GB |

Do **not** load real PII until rows 1–20 pass on synthetic data **and** legal/security approval is recorded.

---

# Phase 6 — Cost and safety (PREP + ongoing MANUAL)

## Always Free eligibility checklist

- [ ] Shape shows Always Free eligible (A1 Flex within 2 OCPU / 12 GB)  
- [ ] Boot + block volumes ≤ **200 GB** tenancy Always Free block  
- [ ] No extra paid shapes, autonomous DBs, or large Object Storage beyond free  
- [ ] Reserved public IP **attached** (delete unused reserved IPs)  
- [ ] Cost Analysis ≈ **0** after 48–72 hours  
- [ ] Budget alert set at a low threshold (e.g. $1) if card on file  

## Cloudflare Free

- Named Tunnel included on Free plan for normal account tunnel counts.  
- Needs a domain on Cloudflare.  
- Workers/Pages unused by this design — no Workers request burn from the portal itself.

## Unexpected charge vectors

| Risk | Avoidance |
| ---- | --------- |
| Non–Always Free VM shape | Only A1 within free OCPU/RAM |
| Boot volume > free block pool | Stay ≤ 200 GB total |
| Unattached reserved public IP | Attach or delete |
| PAYG upgrade without quotas | Compartment quotas; spend alerts |
| Object Storage / snapshots beyond free | Track usage |
| SMTP paid overage | Stay in free tier or set provider caps |

---

# Troubleshooting (MANUAL)

| Symptom | Likely cause | Fix |
| ------- | ------------ | --- |
| SSH OK, site timeout | Security List or iptables | Open 80/443 both layers (Path A) |
| ACME fail | DNS not pointing / port 80 blocked | Fix DNS; use Path B tunnel instead |
| API won’t start | Weak secrets / localhost CORS | Fix `.env`; recreate api |
| CV stuck pending | Worker unhealthy | `logs worker`; rebuild api image |
| Login cookie missing | `WEB_BASE_URL`/`CORS` mismatch or HTTP | Match https hostname; Secure cookies |
| `out of host capacity` | Regional A1 shortage | Retry AD/region wait; VPS fallback |
| OOM kills | OCR spike | Keep concurrency=1; check `dmesg` / `docker stats` |
| Tunnel 502 | Caddy down | `curl http://127.0.0.1/health`; fix compose |

---

# Rollback instructions (MANUAL)

### Rollback application release

```bash
cd /opt/hr-portal
git fetch && git checkout PREVIOUS_GOOD_REF
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml exec api alembic upgrade head
# If migration is irreversible, restore DB from backup instead
```

### Rollback data

```bash
./scripts/restore.sh KNOWN_GOOD_STAMP
```

### Rollback public exposure

```bash
# Path A: remove 80/443 Security List rules; stop caddy
docker compose -f docker-compose.prod.yml stop caddy

# Path B: stop tunnel
sudo systemctl stop cloudflared
```

### Full abort

```bash
docker compose -f docker-compose.prod.yml down
# Volumes retained (data kept). Only use "-v" if you intentionally destroy data.
```

Then terminate OCI instance from console **after** offsite backup verified.

---

# Suggested execution order after your approval

1. Approve risks (card on file, public HTTPS, PII policy).  
2. Create A1 VM (console).  
3. Run **exact first command**: SSH.  
4. Phase 2 host + Docker + `.env` + build GATE.  
5. Phase 3 URL (Tunnel **or** public IP).  
6. Phase 5 synthetic tests.  
7. Phase 4 offsite backups.  
8. Only then consider real HR data.

---

# End-state summary

| Question | Answer |
| -------- | ------ |
| **Deployment readiness verdict** | **READY TO EXECUTE MANUALLY** after you approve; **NOT** auto-deployed; **NOT** cleared for real PII until B1–B6 + Phase 5 pass |
| **Remaining blockers** | B1 ARM live build, B2 hostname, B3 SMTP, B4 offsite backups, B5 OCI VM, B6 secrets on host |
| **Exact first command** | `ssh -i /path/to/your-oci-key ubuntu@YOUR_PUBLIC_OR_BASTION_IP` (after VM exists) |
| **Expected cost** | **₹0/month** compute/storage/tunnel if Always Free + Cloudflare Free; domain/SMTP may add cost; watch unattached IPs and non-free shapes |
| **Risks needing approval** | OCI signup/card verification, public exposure of HR app, real PII, offsite backup location, domain purchase, paid VPS fallback |

**Waiting for your approval before any infrastructure or configuration changes.**

---

## Related documents

- [PRODUCTION_HOSTING_AUDIT.md](./PRODUCTION_HOSTING_AUDIT.md)  
- [ORACLE_DEPLOYMENT_READINESS.md](./ORACLE_DEPLOYMENT_READINESS.md)  
- [BACKUP-RESTORE.md](./BACKUP-RESTORE.md)  
- [SECURITY-CHECKLIST.md](./SECURITY-CHECKLIST.md)  
- [DEPLOY.md](./DEPLOY.md)  
- [CLOUDFLARE-TUNNEL-SETUP.md](./CLOUDFLARE-TUNNEL-SETUP.md) — Quick Tunnel only; **not** for permanent prod
