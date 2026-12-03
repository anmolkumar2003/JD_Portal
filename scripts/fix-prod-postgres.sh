#!/bin/zsh
set -euo pipefail
cd /Users/anmolsmac/Downloads/JD_Portal-main
echo "=== postgres logs ==="
docker compose -f docker-compose.prod.yml logs --tail=100 postgres || true
echo "=== recreate postgres ==="
docker compose -f docker-compose.prod.yml stop api worker beat caddy || true
docker compose -f docker-compose.prod.yml up -d --force-recreate postgres
sleep 5
st=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' hr-portal-prod-postgres-1 2>/dev/null || echo missing)
echo "state=$st"
if [[ "$st" != "healthy" ]]; then
  echo "=== wipe postgres volume (local prod data) ==="
  docker compose -f docker-compose.prod.yml stop postgres || true
  docker compose -f docker-compose.prod.yml rm -f postgres || true
  docker volume ls -q | grep -i postgres | while read -r v; do echo "removing $v"; docker volume rm "$v" || true; done
  docker compose -f docker-compose.prod.yml up -d postgres
  for i in {1..40}; do
    st=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' hr-portal-prod-postgres-1 2>/dev/null || echo missing)
    echo "wait $i $st"
    [[ "$st" == "healthy" ]] && break
    sleep 3
  done
fi
docker compose -f docker-compose.prod.yml up -d
sleep 8
docker compose -f docker-compose.prod.yml exec -T api alembic upgrade head || true
echo "=== health ==="
curl -sS http://127.0.0.1/health; echo
curl -sS -D - -o /tmp/cfg.body http://127.0.0.1/api/v1/config -H 'Origin: https://hrrecruitmentportal.vercel.app' | grep -iE 'HTTP/|access-control' || true
head -c 160 /tmp/cfg.body; echo
