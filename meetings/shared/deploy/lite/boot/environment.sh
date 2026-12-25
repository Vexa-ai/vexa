# shellcheck shell=bash
# What each program inside the container is given. supervisord refuses to start a program whose config
# names a variable that does not exist, so every optional setting gets a default here (empty is a value).

# Every optional setting that is not a secret made here, a database address or a storage key.
default_service_settings() {
  # ─── admin-api's bind address. Loopback by default: only the in-container services reach it. An operator
  #     whose own control plane mints users and keys from another container on a private network (a stack
  #     that publishes no admin port) sets ADMIN_API_HOST=0.0.0.0. Each route keeps its own credential (the
  #     admin token, the internal secret, or a person's key), but the port speaks plain HTTP: never publish it.
  export ADMIN_API_HOST="${ADMIN_API_HOST:-127.0.0.1}"

  # ─── The uids the runtime gives meeting bots (runtime config.v1). The default range needs a full 32-bit user
  #     namespace; in a rootless container (65,536 ids) name one inside it, e.g. 40000 and 20000. The runtime
  #     refuses to start on a range that meets the ids of subjects, shared workspaces or the image's accounts.
  export RUNTIME_WORKLOAD_UID_BASE="${RUNTIME_WORKLOAD_UID_BASE:-1500000000}"
  export RUNTIME_WORKLOAD_UID_SLOTS="${RUNTIME_WORKLOAD_UID_SLOTS:-1000000}"

  # ─── Defaults for every var supervisord interpolates (empty is fine; must be SET) ─────────────────
  export LOG_LEVEL="${LOG_LEVEL:-info}"
  # What the gateway answers at GET /version: the release this container was pulled as.
  export VEXA_VERSION="${VEXA_VERSION:-${IMAGE_TAG:-}}"
  export VEXA_REVISION="${VEXA_REVISION:-}"
  export DISPLAY="${DISPLAY:-:99}"
  # Unproven features (mcp and meeting-api read it; the list is in
  # shared/docs/docs/configuration.mdx). Empty = the release default, every one off; `all` switches
  # every one on (a dev box), a comma list just those. Pass it with `docker run -e VEXA_FEATURES=all …`.
  export VEXA_FEATURES="${VEXA_FEATURES:-}"
  # Which MCP tools a caller is shown and may call (vexa_mcp/visibility.py). Empty = every tool.
  export VEXA_MCP_TOOLS_ALLOW="${VEXA_MCP_TOOLS_ALLOW:-}"
  export VEXA_MCP_TOOLS_DENY="${VEXA_MCP_TOOLS_DENY:-}"
  export VEXA_MCP_TOOLS_COHORT="${VEXA_MCP_TOOLS_COHORT:-}"
  # Who may sign in besides existing users and admins (admin-api reads it and decides for every sign-in, the
  # dashboard's included). With no list, ALLOW_REGISTRATIONS below decides who gets an account in the dashboard.
  export VEXA_SIGNIN_ALLOW="${VEXA_SIGNIN_ALLOW:-}"
  # The administrators, comma-separated full addresses (admin-api reads it).
  # Naming them closes the admin claim — set it whenever Lite is reachable from outside.
  export VEXA_ADMIN_EMAILS="${VEXA_ADMIN_EMAILS:-}"
  # The ADMIN ACCOUNT — one fresh address, the only account that writes the company layer `_global`
  # (and that has nothing else). Empty = nobody writes `_global`. `docker run -e VEXA_ADMIN_ACCOUNT=…`.
  export VEXA_ADMIN_ACCOUNT="${VEXA_ADMIN_ACCOUNT:-}"
  # The mail relay the dashboard sends the sign-in link through — the deployment's VEXA_MAIL_SMTP_*
  # family (see meetings/shared/deploy/compose/.env.example). User and password: both, or neither.
  export SMTP_HOST="${SMTP_HOST:-${VEXA_MAIL_SMTP_HOST:-}}"
  export SMTP_PORT="${SMTP_PORT:-${VEXA_MAIL_SMTP_PORT:-}}"
  export SMTP_FROM="${SMTP_FROM:-${VEXA_MAIL_SMTP_FROM:-}}"
  export SMTP_USER="${SMTP_USER:-${VEXA_MAIL_SMTP_USER:-}}"
  export SMTP_PASS="${SMTP_PASS:-${VEXA_MAIL_SMTP_PASSWORD:-}}"
  export SMTP_SECURE="${SMTP_SECURE:-${VEXA_MAIL_SMTP_SECURE:-}}"
  # Sign-in with Microsoft (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET pass through as they are).
  export AZURE_AD_CLIENT_ID="${AZURE_AD_CLIENT_ID:-${MICROSOFT_CLIENT_ID:-}}"
  export AZURE_AD_CLIENT_SECRET="${AZURE_AD_CLIENT_SECRET:-${MICROSOFT_CLIENT_SECRET:-}}"
  export AZURE_AD_TENANT_ID="${AZURE_AD_TENANT_ID:-${MICROSOFT_TENANT_ID:-}}"
  # Closed by default: only accounts that exist may sign in at the dashboard.
  export ALLOW_REGISTRATIONS="${ALLOW_REGISTRATIONS:-false}"

  export DEFAULT_BOT_NAME="${DEFAULT_BOT_NAME:-Vexa}"
  # After how many days a finished meeting is erased (empty = never).
  export MEETING_RETENTION_DAYS="${MEETING_RETENTION_DAYS:-}"
  export SIGNAL_TAPE_MAX_AGE_DAYS="${SIGNAL_TAPE_MAX_AGE_DAYS:-}"
  export SIGNAL_TAPE_PROMOTED_MAX_AGE_DAYS="${SIGNAL_TAPE_PROMOTED_MAX_AGE_DAYS:-}"
  export SIGNAL_TAPE_KEEP_DAYS="${SIGNAL_TAPE_KEEP_DAYS:-}"
  export SIGNAL_TAPE_FAULT_DAYS="${SIGNAL_TAPE_FAULT_DAYS:-}"
  export VEXA_CAPTURE_SIGNAL_TERMS="${VEXA_CAPTURE_SIGNAL_TERMS:-}"
  export VEXA_CAPTURE_SIGNAL_NOTICE="${VEXA_CAPTURE_SIGNAL_NOTICE:-}"
  # It is handed on inside a quoted line of the supervisor's file.
  case "$VEXA_CAPTURE_SIGNAL_NOTICE" in
      *'"'*) echo "ERROR: VEXA_CAPTURE_SIGNAL_NOTICE holds a double quote - refusing to start. Write it without one." >&2
             exit 1;;
  esac
  # The deployment's default transcription language (empty = none): a code, and/or a comma list.
  export DEFAULT_TRANSCRIPTION_LANGUAGE="${DEFAULT_TRANSCRIPTION_LANGUAGE:-}"
  export DEFAULT_TRANSCRIPTION_ALLOWED_LANGUAGES="${DEFAULT_TRANSCRIPTION_ALLOWED_LANGUAGES:-}"

  # Optional Google Meet speaker-stream tuning. Empty values preserve bot defaults; the runtime
  # profile forwards configured values to every spawned bot process.
  export BOT_ALONE_SILENCE_WINDOW_MS="${BOT_ALONE_SILENCE_WINDOW_MS:-}"
  export BOT_NEVER_HEARD_WINDOW_MS="${BOT_NEVER_HEARD_WINDOW_MS:-}"
  export BOT_PEOPLE_STILL_HERE_WINDOW_MS="${BOT_PEOPLE_STILL_HERE_WINDOW_MS:-}"
  export BOT_MAX_ACTIVE_MS="${BOT_MAX_ACTIVE_MS:-}"
  export BOT_SPEAKER_MIN_AUDIO_SEC="${BOT_SPEAKER_MIN_AUDIO_SEC:-}"
  export BOT_SPEAKER_SUBMIT_INTERVAL_SEC="${BOT_SPEAKER_SUBMIT_INTERVAL_SEC:-}"
  export BOT_SPEAKER_CONFIRM_THRESHOLD="${BOT_SPEAKER_CONFIRM_THRESHOLD:-}"
  export BOT_SPEAKER_MAX_BUFFER_SEC="${BOT_SPEAKER_MAX_BUFFER_SEC:-}"
  export BOT_SPEAKER_IDLE_TIMEOUT_SEC="${BOT_SPEAKER_IDLE_TIMEOUT_SEC:-}"
  export BOT_SPEAKER_MIN_FINAL_AUDIO_SEC="${BOT_SPEAKER_MIN_FINAL_AUDIO_SEC:-}"
  export BOT_STT_TIMEOUT_SEC="${BOT_STT_TIMEOUT_SEC:-}"
  export BOT_TRANSCRIPTION_LATENCY="${BOT_TRANSCRIPTION_LATENCY:-}"
  export BOT_STT_CONFIDENCE_FILTER="${BOT_STT_CONFIDENCE_FILTER:-}"
  export BOT_TRANSCRIPT_RECONFIRM_SEC="${BOT_TRANSCRIPT_RECONFIRM_SEC:-}"
  export BOT_STT_HOTWORDS="${BOT_STT_HOTWORDS:-}"
  export BOT_STT_PROMPT="${BOT_STT_PROMPT:-}"
  export BOT_LANGUAGE_RECHECK_SEC="${BOT_LANGUAGE_RECHECK_SEC:-}"
  export VEXA_MISSED_OPEN_MS="${VEXA_MISSED_OPEN_MS:-}"
  export VEXA_CAPTURE_SIGNAL_MAX_BYTES="${VEXA_CAPTURE_SIGNAL_MAX_BYTES:-}"
  export VEXA_CAPTURE_SIGNAL_PART_BYTES="${VEXA_CAPTURE_SIGNAL_PART_BYTES:-}"
  export VEXA_SCREENSHOT_DIR="${VEXA_SCREENSHOT_DIR:-}"
  export VEXA_GOOGLE_JOIN_MAX_KNOCKS="${VEXA_GOOGLE_JOIN_MAX_KNOCKS:-}"
  export VEXA_GOOGLE_REKNOCK_BACKOFF_MS="${VEXA_GOOGLE_REKNOCK_BACKOFF_MS:-}"
  export VEXA_GOOGLE_REKNOCK_WIPE="${VEXA_GOOGLE_REKNOCK_WIPE:-}"
  export VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE="${VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE:-}"
  # Teams CSRC transport-sensor inactivity window (ms); empty keeps the bot's measured 800 ms.
  export VEXA_CSRC_INACTIVE_MS="${VEXA_CSRC_INACTIVE_MS:-}"
  # off = no second request to enter a Teams call that gives no sound stream.
  export VEXA_TEAMS_SECOND_ENTRY="${VEXA_TEAMS_SECOND_ENTRY:-}"
  # false = the bot's browser does not hide that it is automated.
  export BOT_HIDE_AUTOMATION="${BOT_HIDE_AUTOMATION:-}"
  # Screen recording, off by default.
  export RECORD_VIDEO="${RECORD_VIDEO:-}"
  export RECORD_VIDEO_CODEC="${RECORD_VIDEO_CODEC:-}"
  export VIDEO_HWACCEL="${VIDEO_HWACCEL:-}"
  # Keep who was in a finished meeting, off by default.
  export RETAIN_PARTICIPANTS="${RETAIN_PARTICIPANTS:-}"
  export TTS_SERVICE_URL="${TTS_SERVICE_URL:-}"
  export TTS_API_TOKEN="${TTS_API_TOKEN:-}"
  export TTS_VOICE="${TTS_VOICE:-}"
  # Bots may speak: on with a speech service, or when set.
  export VEXA_BOT_VOICE="${VEXA_BOT_VOICE:-${TTS_SERVICE_URL:+true}}"

  export TRANSCRIPTION_SERVICE_URL="${TRANSCRIPTION_SERVICE_URL:-}"
  export TRANSCRIPTION_SERVICE_TOKEN="${TRANSCRIPTION_SERVICE_TOKEN:-}"
  # STT model id for validating backends (Groq/vLLM); empty → whisper-1.
  export TRANSCRIPTION_MODEL="${TRANSCRIPTION_MODEL:-}"
  export TRANSCRIPTION_HEALTH_PROBE="${TRANSCRIPTION_HEALTH_PROBE:-audio}"

  # Optional operator-owned service-authority.v1 boundary. The config stays credential-free; the
  # signing secret remains a separate inherited environment value and is never printed below.
  export VEXA_SERVICE_AUTHORITY_CONFIG="${VEXA_SERVICE_AUTHORITY_CONFIG:-}"
  export VEXA_SERVICE_AUTHORITY_SECRET="${VEXA_SERVICE_AUTHORITY_SECRET:-}"
  export VEXA_PARTICIPANT_AUDIO="${VEXA_PARTICIPANT_AUDIO:-false}"
  export VEXA_ZOOM_LEAVE_OUT="${VEXA_ZOOM_LEAVE_OUT:-false}"
  export VEXA_SYSTEM_WEBHOOK_URL="${VEXA_SYSTEM_WEBHOOK_URL:-}"
  export VEXA_SYSTEM_WEBHOOK_SECRET="${VEXA_SYSTEM_WEBHOOK_SECRET:-}"
  export VEXA_SYSTEM_WEBHOOK_ALLOW_PRIVATE_HTTP="${VEXA_SYSTEM_WEBHOOK_ALLOW_PRIVATE_HTTP:-false}"
  export VEXA_SYSTEM_WEBHOOK_TIMEOUT_S="${VEXA_SYSTEM_WEBHOOK_TIMEOUT_S:-10}"
  export VEXA_SYSTEM_WEBHOOK_TARGETS="${VEXA_SYSTEM_WEBHOOK_TARGETS:-}"
  export VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS="${VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS:-}"
  export READ_LOG_ENABLED="${READ_LOG_ENABLED:-false}"
  export READ_LOG_STRICT="${READ_LOG_STRICT:-false}"
  export READ_LOG_KEEP_DAYS="${READ_LOG_KEEP_DAYS:-}"
  export READ_LOG_DATABASE_URL="${READ_LOG_DATABASE_URL:-}"

  # A company IdP the bot-account sign-in browser may also reach (comma-separated exact hosts; no wildcards).
  export VEXA_BOT_SIGNIN_EXTRA_HOSTS="${VEXA_BOT_SIGNIN_EXTRA_HOSTS:-}"

  # Gateway edge guard (fastapi-guard): ON by default with generous limits.
  # Opt out with -e GUARD_ENABLED=false on the container. Other GUARD_* tuning keys
  # (GUARD_RATE_LIMIT_RPM, GUARD_TRUSTED_PROXIES, …) flow through container env untouched.
  export GUARD_ENABLED="${GUARD_ENABLED:-true}"
  export GUARD_WS_ENABLED="${GUARD_WS_ENABLED:-false}"

  # Process-backend launcher — a DEFAULT ONLY: an operator-provided BOT_COMMAND on the container env
  # wins. supervisord interpolates it into the runtime program via %(ENV_…)s — never hardcode it there (that clobbers operator env).
  export BOT_COMMAND="${BOT_COMMAND:-/usr/local/bin/vexa-bot-launch}"

  # The dashboard. With no mail and no OAuth configured, the first-run door is a sign-in link the
  # container prints at start (provision-key.sh); `docker exec <container> vexa-signin-link` prints a
  # fresh one.
  export VEXA_PUBLIC_API_URL="${VEXA_PUBLIC_API_URL:-http://localhost:8056}"
  export DASHBOARD_PUBLIC_URL="${DASHBOARD_PUBLIC_URL:-http://localhost:3001}"
  export DASHBOARD_TRUSTED_PROXIES="${DASHBOARD_TRUSTED_PROXIES:-}"
}

# Root's directories and the bots' display sockets, with their modes, at every start.
prepare_directories() {
  # Root's runtime directory (the rendered supervisor config, Valkey's config, the self-host keys), its
  # mode set at every start, before anything writes into it: a restarted container keeps the directory
  # and whatever mode it had. Nothing but root reads it, and every file already in it is root's alone.
  mkdir -p /run/vexa && chown root:root /run/vexa && chmod 0700 /run/vexa
  chmod -R go-rwx /run/vexa/*  2>/dev/null || true

  # No shared X display: each meeting bot starts its own (bin/vexa-bot-launch), as its own uid, with a
  # cookie only it holds. Their sockets go in /tmp/.X11-unix, which must be root's and sticky so no bot
  # can remove or replace another's; it is made afresh at every start, with any lock or socket a
  # previous run left.
  rm -rf /tmp/.X11-unix /tmp/.X*-lock
  mkdir -m 1777 /tmp/.X11-unix

  # The Valkey data directory holds every stream of every tenant: root's only.
  mkdir -p /var/lib/redis /var/run/redis
  { chown root:root /var/lib/redis && chmod 0700 /var/lib/redis; } \
      || echo "WARNING: could not make /var/lib/redis root's own." >&2
}

# What this container runs with, never a password or a key.
print_configuration() {
  echo "Configuration:"
  echo "  - Redis URL:        $(printf '%s' "$REDIS_URL" | sed -E 's#//[^@/]*@#//***@#')"
  echo "  - Database:         postgresql+asyncpg://${DB_USER}:***@${DB_HOST}:${DB_PORT}/${DB_NAME}"
  echo "  - Transcription:    ${TRANSCRIPTION_SERVICE_URL:-NOT SET (bots capture, no transcript)}"
  echo "  - Object storage:   ${MINIO_ENDPOINT:-NOT SET (recordings disabled)}"
  echo "  - Log level:        ${LOG_LEVEL}"
  echo ""
}

# Given the container's command: starts the helper only when that is supervisord.
print_first_signin_link() {
  # Background: once admin-api is up, print the first sign-in link. Only meaningful for the supervisord CMD (the real bring-up).
  case "$*" in
      *supervisord*) /usr/local/bin/provision-key.sh & ;;
  esac
}

# Given the container's command. Hands each rendered secret only to the programs that hold it.
render_supervisord_config() {
  # The supervisor config supervisord runs: the shipped template with the four secrets that only some
  # programs may hold in place, root-only. Refuses (and the container stops) on a value it cannot write.
  case "$*" in
      *supervisord*)
          printf '%s\n' "$runtime_api_token" "$runtime_callback_secret" "$meeting_token_secret" "$bot_redis_password_secret" \
              | python3 /usr/local/bin/render-supervisord /etc/supervisor/conf.d/vexa.conf /run/vexa/supervisord.conf \
              || exit 1 ;;
  esac
  unset runtime_api_token runtime_callback_secret meeting_token_secret bot_redis_password_secret
  # Valkey's password reaches it in a root-only config file, never on its command line: every process
  # in the container can read any process's command line.
  ( umask 077; printf 'requirepass "%s"\n' "$(printf '%s' "$REDIS_PASSWORD" | sed 's/[\\"]/\\&/g')" > /run/vexa/valkey.conf )
}
