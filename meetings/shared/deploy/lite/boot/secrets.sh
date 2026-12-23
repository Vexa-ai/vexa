# shellcheck shell=bash
# The secrets a Lite container needs: each is taken from the operator, minted, or refused.

# The keys the services share. Stops the container on a published admin key.
mint_or_refuse_secrets() {
  # The admin tier, on the same terms as the internal tier below and for a LARGER blast radius:
  # this token mints an API key for ANY user and HS256-signs every per-spawn MeetingToken. It
  # defaulted to the published literal `changeme`, so every lite stack nobody configured shared one
  # admin secret that is in this repository (A19). lite is ONE container, so the fallback can be
  # MINTED per boot: admin-api, meeting-api, the dashboard and provision-key all read
  # it from this same environment. Set ADMIN_API_TOKEN (or ADMIN_TOKEN) explicitly when something
  # outside the container has to present it.
  given_admin_token="${ADMIN_API_TOKEN:-${ADMIN_TOKEN:-}}"
  export ADMIN_API_TOKEN="${given_admin_token:-$(python3 -c "import secrets; print(secrets.token_hex(32))")}"
  # A given key that this repository ever published is refused here, as admin-api, meeting-api and
  # flows refuse it at boot (fact admin-token-placeholders); `make up` replaces one in .env.
  case "$ADMIN_API_TOKEN" in
      vexa-internal-secret|lite-internal-secret|changeme|change-me|CHANGE-ME|default|secret|dev-admin-token|CHANGE_ME|ci-admin-token|gate-admin-token|test-admin-token|test-admin-token-t3|vexa-admin-token|vexa-admin-token-2024|token|strong-random-token|your-secret|your-secret-token|your-secret-admin-token|your-secure-admin-token|your-admin-token|your-admin-api-token|your_admin_api_token|your_admin_api_key|your_admin_api_key_here|YOUR_ADMIN_KEY|YOUR_ADMIN_API_KEY|YOUR_ADMIN_TOKEN_FROM_DOTENV|admin-secret|admin-key|test-admin-key)
          echo "ERROR: ADMIN_API_TOKEN / ADMIN_TOKEN is a value published in the Vexa repository - refusing to start." >&2
          echo "  make -C meetings/shared/deploy/lite up mints one into .env; by hand: openssl rand -hex 32." >&2
          exit 1;;
  esac
  # Two keys of meeting-api: one signs the token each bot carries, the other each bot's own Redis password
  # is derived from. Unset, each takes the admin key the operator gave, which earlier releases used for
  # both, so every token and password stays the same; with no admin key given each is minted. Not exported:
  # rendered into meeting-api's environment= alone, like the two of the runtime below.
  meeting_token_secret="${MEETING_TOKEN_SECRET:-${given_admin_token:-$(python3 -c "import secrets; print(secrets.token_hex(32))")}}"
  bot_redis_password_secret="${BOT_REDIS_PASSWORD_SECRET:-${given_admin_token:-$(python3 -c "import secrets; print(secrets.token_hex(32))")}}"
  unset given_admin_token
  unset MEETING_TOKEN_SECRET
  unset BOT_REDIS_PASSWORD_SECRET
  # The internal tier. lite is ONE container, so every service that shares this secret shares this
  # process's environment — which means the fallback can be MINTED per boot instead of shipped as
  # a literal. `lite-internal-secret` was published in this repository and was the exact value
  # agent-api's _internal_caller compared against, so anyone who could reach the port was the
  # internal tier. A random per-boot value keeps the one-command quickstart working and is
  # nobody's to guess; set INTERNAL_API_SECRET explicitly when something outside talks in.
  export INTERNAL_API_SECRET="${INTERNAL_API_SECRET:-$(python3 -c "import secrets; print(secrets.token_hex(32))")}"
  # The runtime caller credential: the runtime refuses every workload/schedule call without it. It is
  # NOT exported — every supervisord program inherits supervisord's environment — but rendered into the
  # environment= of the runtime, agent-api and meeting-api only (bin/render-supervisord, below). Minted
  # per boot like the internal tier; pass RUNTIME_API_TOKEN to fix it.
  runtime_api_token="${RUNTIME_API_TOKEN:-$(python3 -c "import secrets; print(secrets.token_hex(32))")}"
  # The secret the runtime signs its events to meeting-api with, held by those two alone and rendered the
  # same way. Unset, it takes a given RUNTIME_API_TOKEN, which earlier releases signed with, or is minted.
  runtime_callback_secret="${RUNTIME_CALLBACK_SECRET:-${RUNTIME_API_TOKEN:-$(python3 -c "import secrets; print(secrets.token_hex(32))")}}"
  unset RUNTIME_API_TOKEN
  unset RUNTIME_CALLBACK_SECRET
  # The worker toolbelt: agent-api signs each worker's delegation token, admin-api verifies it.
  export VEXA_MCP_DELEGATION_SECRET="${VEXA_MCP_DELEGATION_SECRET:-$(python3 -c "import secrets; print(secrets.token_hex(32))")}"
  # The model proxy's sealing key (H5/W1): agent-api seals each turn's model route with it before the
  # route rests in Redis, and the model proxy opens it. Minted per boot like the two above; a restart
  # ends every worker, and with them every route sealed under the old key.
  export VEXA_MODEL_PROXY_SECRET="${VEXA_MODEL_PROXY_SECRET:-$(python3 -c "import secrets; print(secrets.token_hex(32))")}"
  # The secret a client presents to mint a SESSION credential at admin-api (POST /internal/sessions).
  # Minted per boot like the two above; sessions end with the boot's key.
  export VEXA_TERMINAL_SESSION_SECRET="${VEXA_TERMINAL_SESSION_SECRET:-$(python3 -c "import secrets; print(secrets.token_hex(32))")}"
}

# Names the state directory and makes the key pair in it, or keeps the one that is there.
make_gateway_key_pair() {
  lite_state_dir="${VEXA_LITE_STATE_DIR:-/var/lib/vexa/state}"
  export VEXA_LITE_STATE_DIR="$lite_state_dir"
  # gateway-identity.v1 — the gateway signs the identity it resolved with an Ed25519 PRIVATE key;
  # agent-api and meeting-api verify with the PUBLIC key and cannot sign. The pair is generated on the
  # first boot into $VEXA_LITE_STATE_DIR/identity (0700, the private key 0600) and reused on every
  # later one, so a restart keeps it; mount a volume there to keep it across re-creating the
  # container. supervisord names the signing key to [program:gateway] alone and the public key to
  # agent-api and meeting-api. Every Lite program is a root process in one container, so the file
  # mode, not a mount, is what keeps the agent workers (non-root) away from it. Delete
  # identity/signing-key.pem and restart to rotate. Prints which file it wrote, never a key.
  mkdir -p -m 0700 "$lite_state_dir/identity"
  /opt/venvs/gateway/bin/python /app/gateway/vexa_gateway/admission/identity_token.py keygen \
      "$lite_state_dir/identity/signing-key.pem" "$lite_state_dir/identity/public-key.pem"
}

# The two keys that stay the same across restarts, kept in the state directory.
keep_signing_keys() {
  # The dashboard's signing secret — it signs the sign-in cookies and every sign-in link, so it has NO
  # published default. Unset, it is minted on first boot and kept in $VEXA_LITE_STATE_DIR (default
  # /var/lib/vexa/state), so a restart of this container keeps sessions and links valid. Mount a volume
  # there, or pass NEXTAUTH_SECRET (`openssl rand -hex 32`), to keep it across re-creating the container.
  export NEXTAUTH_SECRET="${NEXTAUTH_SECRET:-$(/usr/local/bin/persisted-secret "$lite_state_dir/nextauth-secret")}"
  # The key agent-api signs each dispatch's identity token with. Its old default was published in this
  # repository and agent-api refuses to boot on it. Unset, it is minted on the first boot and kept in
  # $VEXA_LITE_STATE_DIR like the dashboard's secret. A .env seeded from an older compose .env may still
  # carry the published value; that one is set aside for the kept key, with a warning.
  if [ "${VEXA_DISPATCH_SIGNING_KEY:-}" = "dev-dispatch-signing-key" ]; then
      echo "WARNING: VEXA_DISPATCH_SIGNING_KEY holds the value published in the Vexa repository; using the key kept in $lite_state_dir instead." >&2
      unset VEXA_DISPATCH_SIGNING_KEY
  fi
  export VEXA_DISPATCH_SIGNING_KEY="${VEXA_DISPATCH_SIGNING_KEY:-$(/usr/local/bin/persisted-secret "$lite_state_dir/dispatch-signing-key")}"
}
