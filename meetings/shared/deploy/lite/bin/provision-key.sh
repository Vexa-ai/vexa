#!/bin/bash
# Prints the first sign-in link. Runs in the background from the entrypoint: once admin-api is up, it
# makes the self-host person and prints a link that signs them in at the dashboard, for whoever reads
# the container log. `vexa-signin-link` prints a fresh one at any time.
set -u

# `docker exec` does not see what the entrypoint minted, so vexa-signin-link reads the admin key from
# this file. Root's alone, like the rest of /run/vexa.
( umask 077; printf '%s\n' "${ADMIN_API_TOKEN:-}" > /run/vexa/admin-token.new ) \
    && mv -f /run/vexa/admin-token.new /run/vexa/admin-token

echo "[provision-key] waiting for admin-api..."
for _ in $(seq 1 60); do
    curl -sf -o /dev/null http://localhost:8001/health 2>/dev/null && break
    sleep 2
done

if LINK="$(/usr/local/bin/vexa-signin-link self-host@vexa.ai)"; then
    echo "[provision-key] ============================================================"
    echo "[provision-key] Sign in to the dashboard (valid for 15 minutes):"
    echo "[provision-key]   $LINK"
    echo "[provision-key] A new link any time: docker exec <this container> vexa-signin-link"
    echo "[provision-key] ============================================================"
else
    echo "[provision-key] WARN: no sign-in link printed (see the line above); sign in with a configured provider"
fi
