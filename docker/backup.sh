#!/bin/sh
# Saves the whole database once a day in backups/, keeps 14 days, and sends each file to
# BACKUP_UPLOAD_URL if that is set. Looks every half hour, so a restart does no harm.
#   docker compose exec backup sh /backup.sh now      saves at once
# The texts in it are encrypted. The key for them is not in it: keep that somewhere else.
set -u
umask 077
cd /backups || exit 1

save() {
    name="autobot-$(date -u +%Y%m%d-%H%M%S).dump"
    if pg_dump "$DATABASE_URL" --schema=public --format=custom --no-owner --file="$name.part" \
        && pg_restore --list "$name.part" >/dev/null; then
        mv "$name.part" "$name"
        chown "$(stat -c %u:%g .)" "$name"
        echo "Saved $name ($(du -h "$name" | cut -f1))"
    else
        rm -f "$name.part"
        echo "ERROR: the backup failed. Trying again in half an hour."
        return 1
    fi
}

send() { # what has not been sent yet
    [ -n "${BACKUP_UPLOAD_URL:-}" ] || return 0
    for file in autobot-*.dump; do
        [ -f "$file" ] && [ ! -f ".sent-$file" ] || continue
        # Its errors could show the address, which is a secret.
        if curl --silent --fail --max-time 600 --upload-file "$file" "${BACKUP_UPLOAD_URL%/}/$file" 2>/dev/null; then
            touch ".sent-$file"
            echo "Sent $file"
        else
            echo "ERROR: $file could not be sent."
            return 1
        fi
    done
}

if [ "${1:-}" = now ]; then
    save && send
    exit
fi
while true; do
    [ -n "$(find . -name 'autobot-*.dump' -mmin -1430)" ] || save
    send
    # Old ones go only while there are new ones.
    if [ -n "$(find . -name 'autobot-*.dump' -mtime -2)" ]; then
        find . \( -name 'autobot-*.dump' -o -name '.sent-*' \) -mtime +14 -delete
    fi
    sleep 1800
done
