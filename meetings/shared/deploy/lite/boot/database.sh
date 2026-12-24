# shellcheck shell=bash
# Where the database and Redis are.

# REDIS_URL from its parts or as given, and DB_*. Stops the container on an unset or published password.
resolve_database() {
  # ─── Redis (internal by default; an external REDIS_URL is honored) ────────────────────────────────
  # The internal valkey's default user requires a password, minted per boot unless given. The services
  # connect with it; a bot never does — each connects as a Redis user of its own.
  export REDIS_PASSWORD="${REDIS_PASSWORD:-$(python3 -c "import secrets; print(secrets.token_hex(32))")}"
  if [ -z "${REDIS_URL:-}" ]; then
      export REDIS_HOST="${REDIS_HOST:-localhost}"
      export REDIS_PORT="${REDIS_PORT:-6379}"
      export REDIS_URL="redis://:${REDIS_PASSWORD}@${REDIS_HOST}:${REDIS_PORT}/0"
  fi

  # ─── Database — DB_* only. Each service makes its async URL (postgresql+asyncpg://) from these
  #     itself. We deliberately do NOT export DATABASE_URL:
  #     a plain `postgresql://` would force SQLAlchemy onto the psycopg2 (sync) driver, which lite does
  #     not install (asyncpg only). For an external managed DB, set DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD.
  # The database has no default host: Lite holds none inside it.
  if [ -z "${DB_HOST:-}" ]; then
      echo "ERROR: DB_HOST is unset - Lite has no database inside it; refusing to start." >&2
      echo "  make -C meetings/shared/deploy/lite up runs one beside it; with your own database, pass -e DB_HOST=<its host>." >&2
      exit 1
  fi
  export DB_HOST
  export DB_PORT="${DB_PORT:-5432}"
  export DB_NAME="${DB_NAME:-vexa}"
  export DB_USER="${DB_USER:-postgres}"
  # The database password has no default: the old one, `postgres`, is published in this repository.
  # `make -C meetings/shared/deploy/lite up` mints one into the repo-root .env and sets it on its postgres sidecar; with
  # your own database, pass that database's password. Refused like compose's postgres refuses it.
  case "${DB_PASSWORD:-}" in
      ""|postgres|password|vexa-internal-secret|lite-internal-secret|changeme|change-me|CHANGE-ME|default|secret)
          echo "ERROR: DB_PASSWORD is unset or a value published in the Vexa repository - refusing to start." >&2
          echo "  make -C meetings/shared/deploy/lite up mints one; with your own database, pass -e DB_PASSWORD=<its password>." >&2
          exit 1;;
  esac
  export DB_PASSWORD="${DB_PASSWORD}"
}

# Waits up to a minute, then goes on with a warning.
wait_for_database() {
  # ─── Wait for PostgreSQL (external) ───────────────────────────────────────────────────────────────
  echo "Waiting for PostgreSQL at ${DB_HOST}:${DB_PORT}..."
  for attempt in $(seq 1 30); do
      if pg_isready -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -q 2>/dev/null; then
          echo "PostgreSQL is ready."
          break
      fi
      [ "$attempt" -eq 30 ] && echo "WARNING: PostgreSQL not reachable after 30 attempts; starting anyway."
      sleep 2
  done
  echo ""
}
