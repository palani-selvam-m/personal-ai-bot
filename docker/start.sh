#!/bin/sh
# Gives the settings to the app's own user, who may not read them on the server, and goes on as
# that user. The copies are in memory only.
set -eu
umask 077
mkdir -p /run/app
cp /run/given/env /run/app/env
if [ -s /run/given/pubsub.json ]; then
    cp /run/given/pubsub.json /run/app/pubsub.json
    export GOOGLE_PUBSUB_KEY_FILE=/run/app/pubsub.json
fi
chown -R app /run/app /app/backend/data
export HOME=/home/app
exec setpriv --reuid app --regid app --init-groups --no-new-privs "$@"
