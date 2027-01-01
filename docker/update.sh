#!/bin/sh
# Brings the newest version from GitHub onto this server. A backup is made first.
#   sh docker/update.sh
set -eu
cd "$(dirname "$0")/.."
git pull --ff-only
docker compose build
docker compose run --rm -T backup now
docker compose stop app
docker compose run --rm -T app python -m assistant.interfaces.cli.migrate
docker compose up -d --remove-orphans
docker image prune -f >/dev/null
echo "Updated to: $(git log -1 --format='%h %s')"
