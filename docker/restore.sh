#!/bin/sh
# Puts a saved file into our own database on this server. Everything that is in it now is replaced,
# in one go: if anything fails, nothing has changed.
#   sh docker/restore.sh backups/autobot-....dump
set -eu
cd "$(dirname "$0")/.."
file="${1:?Which file? For example: sh docker/restore.sh backups/autobot-20270110-020000.dump}"
[ -f "$file" ] || { echo "There is no file $file."; exit 1; }
sql() { docker compose exec -T db psql -U autobot -d autobot -v ON_ERROR_STOP=1 -qAt "$@"; }

if [ -n "$(docker compose ps -q --status running app)" ]; then
    echo "Stop the app first: docker compose stop app"; exit 1
fi
docker compose up -d --wait db >/dev/null
echo "Making the tables"
docker compose run --rm -T app python -m assistant.interfaces.cli.migrate

users=$(sql -c "select count(*) from app_users where id <> '00000000-0000-0000-0000-000000000001'")
if [ "$users" != 0 ] && [ "${2:-}" != --replace ]; then
    echo "This database already has $users people. To replace everything in it, add --replace."; exit 1
fi

work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
restore() { docker compose exec -T db pg_restore "$@"; }
restore --list < "$file" > "$work/all"
# Rows only: the tables are there. Not the list of migrations, which belongs to them.
grep ' TABLE DATA public ' "$work/all" | awk '{print $7}' | grep -vx schema_migrations | sort > "$work/saved"
sql -c "select tablename from pg_tables where schemaname = 'public' and tablename <> 'schema_migrations'" | sort > "$work/here"
comm -23 "$work/saved" "$work/here" > "$work/unknown"
comm -13 "$work/saved" "$work/here" > "$work/missing"
if [ -s "$work/missing" ]; then
    echo "The file is from an older version, without: $(tr '\n' ' ' < "$work/missing")"
    echo "Update the old database first with the migrate command, and save it again."; exit 1
fi
[ ! -s "$work/unknown" ] || echo "Left out, this version does not use them: $(tr '\n' ' ' < "$work/unknown")"

set --
while read -r table; do set -- "$@" --table="$table"; done < "$work/here"
restore --data-only --no-owner --file=- "$@" < "$file" > "$work/data"  # stops here if it is broken
{
    echo "begin; set local session_replication_role = replica;"
    echo "truncate $(paste -sd, "$work/here") cascade;"
    grep -vE '^(SET transaction_timeout|\\(un)?restrict)' "$work/data"
    # Counters go on after the highest number in use.
    sql -c "select format('select setval(%L, coalesce((select max(%I) from public.%I), 0) + 1, false);', pg_get_serial_sequence(quote_ident(table_name), column_name), column_name, table_name) from information_schema.columns where table_schema = 'public' and pg_get_serial_sequence(quote_ident(table_name), column_name) is not null"
    echo "commit;"
} > "$work/rows.sql"
echo "Copying the rows"
sql < "$work/rows.sql" >/dev/null
echo "Done. Rows now in the database:"
for table in app_users conversations messages memories jobs; do
    echo "  $table: $(sql -c "select count(*) from $table")"
done
