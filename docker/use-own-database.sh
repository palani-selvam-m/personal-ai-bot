#!/bin/sh
# Moves everything from the database in .env, such as Supabase, into our own on this server.
# The old one is only read, so you can go back: cp .env.before-move .env && docker compose up -d
#   sh docker/use-own-database.sh
set -eu
umask 077
cd "$(dirname "$0")/.."
if grep -q '^COMPOSE_PROFILES=.*db' .env; then echo "The app uses its own database already."; exit 1; fi
password=$(sed -n 's/^POSTGRES_PASSWORD=//p' .env | tail -1)
case "$password" in
    "" | *[!A-Za-z0-9]*) echo "Set POSTGRES_PASSWORD in .env first, letters and digits only."; exit 1 ;;
esac

cp .env .env.before-move
back() {
    cp .env.before-move .env
    docker compose up -d app backup
    echo "NOT moved. The app runs with the old database as before."
}
trap 'back' EXIT
echo "Updating the old database, then saving it. The app is off until this is done."
docker compose stop app
docker compose run --rm -T app python -m assistant.interfaces.cli.migrate
docker compose run --rm -T backup now
file=$(ls -t backups/autobot-*.dump | head -1)

grep -vE '^(DATABASE_URL|COMPOSE_PROFILES)=' .env.before-move > .env
{
    echo "COMPOSE_PROFILES=db"
    echo "DATABASE_URL=postgresql://autobot:$password@db:5432/autobot?sslmode=disable"
} >> .env
sh docker/restore.sh "$file"
trap - EXIT
docker compose up -d
echo "Moved. The app is starting with its own database."
