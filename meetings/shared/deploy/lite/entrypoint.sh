#!/bin/bash
# Boot the Lite container: the order of the steps and nothing else. Each step lives in boot/ and either
# leaves the environment ready for the next one or stops the container with its reason. The schema is not
# a step: admin-api and meeting-api each bring their own tables up to date as they start.
set -e

BOOT=/app/lite/boot
. "$BOOT/environment.sh"
. "$BOOT/database.sh"
. "$BOOT/secrets.sh"
. "$BOOT/storage.sh"

echo "=============================================="
echo "  Vexa Lite — starting container"
echo "=============================================="

default_service_settings        # every variable supervisord interpolates must exist
resolve_database                # DB_* and REDIS_*, refused on a published database password
mint_or_refuse_secrets          # no service starts on a published or empty secret
resolve_storage                 # storage keys, refused when unset or published
make_gateway_key_pair           # made once, kept across restarts
keep_signing_keys               # the dashboard's and agent-api's, made once and kept
prepare_directories             # root's directories, and the bots' display sockets
print_configuration
wait_for_database               # the database is beside the container, not in it
prepare_session_store           # agent-api's chats: its database role and its bucket
print_first_signin_link "$@"    # in the background, once admin-api is up
render_supervisord_config "$@"  # each program gets only the environment it may read

echo "Starting services via supervisord..."
exec "$@"
