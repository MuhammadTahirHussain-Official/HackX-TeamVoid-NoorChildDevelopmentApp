#!/usr/bin/env bash
# Runs on the server: back up, start the new version, check it, go back to the last good version if it is unhealthy.
set -euo pipefail
dc() { docker compose -f docker-compose.staging.yml "$@"; }
healthy() {
  for _ in $(seq 1 30); do
    dc exec -T api python -c "import urllib.request as u;u.urlopen('http://localhost:8000/api/v1/health')" 2>/dev/null && return 0
    sleep 4
  done
  return 1
}
last=$(cat .last_good 2>/dev/null || true)
if [ -n "$last" ]; then dc run --rm backup; fi
dc pull --ignore-buildable 2>/dev/null || true
docker pull "$IMAGE_API:$TAG" && docker pull "$IMAGE_WEB:$TAG"
if dc up -d --no-build && healthy; then
  echo "$TAG" > .last_good
  echo "deployed $TAG"
else
  echo "unhealthy: $TAG"
  if [ -n "$last" ]; then TAG="$last" dc up -d --no-build; echo "rolled back to $last (database changes stay, see docs/runbooks/deploy.md)"; fi
  exit 1
fi
