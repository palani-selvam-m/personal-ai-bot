#!/bin/sh
# Brings the newest version from GitHub onto this server. A backup is made first.
#   sh docker/update.sh            builds it here
#   sh docker/update.sh --sent     uses what docker/send-to-server.ps1 has just sent
set -eu
cd "$(dirname "$0")/.."
git pull --ff-only
[ "${1:-}" = --sent ] || docker compose build
docker compose run --rm -T backup now
docker compose stop app
docker compose run --rm -T app python -m assistant.interfaces.cli.migrate
docker compose up -d --no-build --remove-orphans
docker image prune -f >/dev/null
echo "Updated to: $(git log -1 --format='%h %s')"
