# shellcheck shell=bash
# Object storage: the recordings' endpoint and key pair, and the agent's session store.

# Stops the container when storage is configured with an unset or published key pair.
resolve_storage() {
  export MINIO_ENDPOINT="${MINIO_ENDPOINT:-}"
  export MINIO_ACCESS_KEY="${MINIO_ACCESS_KEY:-}"
  export MINIO_SECRET_KEY="${MINIO_SECRET_KEY:-}"
  export MINIO_BUCKET="${MINIO_BUCKET:-vexa}"
  export MINIO_SECURE="${MINIO_SECURE:-false}"
  # With object storage configured, its credentials must be real: the pair Lite and compose used to
  # default to is published in this repository. `make -C meetings/shared/deploy/lite up` mints a pair into .env and
  # starts its storage sidecar with it; with your own S3, pass that store's keys.
  if [ -n "$MINIO_ENDPOINT" ]; then
      for storage_key in "$MINIO_ACCESS_KEY" "$MINIO_SECRET_KEY"; do
          case "$storage_key" in
              ""|vexa-access-key|vexa-secret-key|minioadmin|changeme|change-me|CHANGE-ME|default|secret|password)
                  echo "ERROR: MINIO_ACCESS_KEY / MINIO_SECRET_KEY are unset or a value published in the Vexa repository - refusing to start." >&2
                  echo "  make -C meetings/shared/deploy/lite up mints a pair; with your own S3, pass -e MINIO_ACCESS_KEY=… -e MINIO_SECRET_KEY=…" >&2
                  exit 1;;
          esac
      done
  fi
  unset storage_key
}

# Belongs to agent-api, and goes with it.
prepare_session_store() {
  # ─── The session store (ADR-0048): its own database role and its own bucket ─────────────────────
  # agent-api never holds the database admin credential or the storage root pair. Here, with both,
  # the store's role is made (grants on agent_session* only) and, on the bundled storage, its bucket
  # and a key scoped to it. Its secrets are minted once into $VEXA_LITE_STATE_DIR (or pass them). A
  # step that fails leaves the store off — chats keep the workspace layout — and never stops Lite.
  # With no object storage (MINIO_ENDPOINT unset) the store is off: transcripts go to S3 only.
  export VEXA_SESSIONS_DB_USER="${VEXA_SESSIONS_DB_USER:-vexa_agent_sessions}"
  export VEXA_SESSIONS_S3_BUCKET="${VEXA_SESSIONS_S3_BUCKET:-vexa-sessions}"
  export VEXA_SESSIONS_S3_ENDPOINT="${VEXA_SESSIONS_S3_ENDPOINT:-$MINIO_ENDPOINT}"
  sessions_operator_key=false
  if [ -n "${VEXA_SESSIONS_S3_ACCESS_KEY:-}" ]; then sessions_operator_key=true; fi
  if [ -z "${VEXA_SESSIONS_DB_PASSWORD:-}" ]; then
      VEXA_SESSIONS_DB_PASSWORD="$(/usr/local/bin/persisted-secret "$lite_state_dir/sessions-db-password")"
  fi
  export VEXA_SESSIONS_DB_PASSWORD="$VEXA_SESSIONS_DB_PASSWORD"
  if [ -n "$VEXA_SESSIONS_S3_ENDPOINT" ]; then
      export VEXA_SESSIONS_S3_ACCESS_KEY="${VEXA_SESSIONS_S3_ACCESS_KEY:-vexa-sessions-$(/usr/local/bin/persisted-secret "$lite_state_dir/sessions-s3-access" | cut -c1-24)}"
      export VEXA_SESSIONS_S3_SECRET_KEY="${VEXA_SESSIONS_S3_SECRET_KEY:-$(/usr/local/bin/persisted-secret "$lite_state_dir/sessions-s3-secret")}"
      case "$VEXA_SESSIONS_S3_ENDPOINT" in http://*|https://*) storage_url="$VEXA_SESSIONS_S3_ENDPOINT";;
          *) if [ "$MINIO_SECURE" = "true" ]; then storage_url="https://$VEXA_SESSIONS_S3_ENDPOINT"; else storage_url="http://$VEXA_SESSIONS_S3_ENDPOINT"; fi;; esac
      VEXA_SESSIONS_S3_OPERATOR_KEY="$sessions_operator_key" STORAGE_ENDPOINT="$storage_url" /opt/venvs/meeting/bin/python /app/storage-tools/storage_init.py --sessions-only \
          || { echo "WARNING: the session store's bucket and key are not ready; chats keep the workspace layout." >&2
               VEXA_SESSIONS_S3_ACCESS_KEY=""; VEXA_SESSIONS_S3_SECRET_KEY=""; }
      unset storage_url
  else
      export VEXA_SESSIONS_S3_ACCESS_KEY=""
      export VEXA_SESSIONS_S3_SECRET_KEY=""
  fi
  if [ -n "$DB_HOST" ]; then
      PYTHONPATH=/app/agent /opt/venvs/agent/bin/python -m control_plane.session_schema init \
          || { echo "WARNING: the session store's database role is not ready; chats keep the workspace layout." >&2
               VEXA_SESSIONS_DB_PASSWORD=""; }
  fi
  unset sessions_operator_key
}
