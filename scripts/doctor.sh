#!/usr/bin/env bash
# Health / resource / disk checks for local Docker (hang diagnosis). Never prints secrets.
set -euo pipefail

COMPOSE="${COMPOSE:-docker compose}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

ok=0
warns=0
fails=0

note() { printf '  %s\n' "$*"; }
pass() { ok=$((ok + 1)); printf 'PASS  %s\n' "$*"; }
warn() { warns=$((warns + 1)); printf 'WARN  %s\n' "$*"; }
fail() { fails=$((fails + 1)); printf 'FAIL  %s\n' "$*"; }

echo "=== JD Portal doctor ==="
echo "cwd: $ROOT"
echo

echo "-- Host disk --"
if df -h /System/Volumes/Data >/dev/null 2>&1; then
  df -h /System/Volumes/Data | tail -1 | awk '{print "Data volume: "$5" used, "$4" free of "$2}'
  pct=$(df -P /System/Volumes/Data | awk 'NR==2{gsub(/%/,"",$5); print $5}')
else
  df -h / | tail -1 | awk '{print "Root: "$5" used, "$4" free of "$2}'
  pct=$(df -P / | awk 'NR==2{gsub(/%/,"",$5); print $5}')
fi
if [ "${pct:-0}" -ge 90 ]; then
  fail "Host disk >= 90% full (${pct}%) — Docker builds and Playwright browsers will fail"
elif [ "${pct:-0}" -ge 80 ]; then
  warn "Host disk >= 80% full (${pct}%)"
else
  pass "Host disk usage ${pct}%"
fi
echo

echo "-- Docker Engine --"
if ! docker info >/dev/null 2>&1; then
  fail "Cannot talk to Docker (is Docker Desktop running?)"
  echo
  echo "Summary: $ok pass, $warns warn, $fails fail"
  exit 1
fi
cpus=$(docker info --format '{{.NCPU}}' 2>/dev/null || echo "?")
mem=$(docker info --format '{{.MemTotal}}' 2>/dev/null || echo 0)
mem_gib=$(python3 -c "print(round($mem/1024/1024/1024, 2))" 2>/dev/null || echo "?")
note "CPUs=$cpus  Memory=${mem_gib} GiB"
if python3 -c "import sys; sys.exit(0 if float('${mem_gib:-0}') >= 7.5 else 1)" 2>/dev/null; then
  pass "Docker Desktop memory looks >= 7.5 GiB"
else
  warn "Docker Desktop memory is ${mem_gib} GiB — recommend 8 GiB+; do not run prod+dev stacks together"
fi
echo

echo "-- docker system df --"
docker system df 2>/dev/null || true
echo

echo "-- Compose services (dev) --"
if $COMPOSE ps >/dev/null 2>&1; then
  $COMPOSE ps
  echo
  for svc in api web postgres redis; do
    cid=$($COMPOSE ps -q "$svc" 2>/dev/null || true)
    if [ -z "$cid" ]; then
      warn "service $svc not running"
      continue
    fi
    health=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || echo unknown)
    mem_usage=$(docker stats --no-stream --format '{{.MemUsage}} ({{.MemPerc}})' "$cid" 2>/dev/null || echo "?")
    if [ "$health" = "healthy" ] || [ "$health" = "running" ]; then
      pass "$svc health=$health mem=$mem_usage"
    else
      fail "$svc health=$health mem=$mem_usage"
    fi
  done
else
  warn "dev compose project not running (docker compose ps failed)"
fi
echo

echo "-- HTTP probes (local ports) --"
for url in http://127.0.0.1:8001/health http://127.0.0.1:3000/; do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url" || echo 000)
  if [ "$code" = "200" ] || [ "$code" = "307" ] || [ "$code" = "308" ]; then
    pass "$url -> $code"
  else
    warn "$url -> $code"
  fi
done
echo

echo "-- Tips --"
note "Prefer one stack at a time (dev OR prod). Dev Next.js alone can use ~1.2–1.4 GiB."
note "Docker Desktop: set CPUs >= 4, Memory >= 8 GiB, keep >=20 GB free disk."
note "Reclaim: docker builder prune -f ; docker system df"
echo
echo "Summary: $ok pass, $warns warn, $fails fail"
if [ "$fails" -gt 0 ]; then
  exit 1
fi
exit 0
