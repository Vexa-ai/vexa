# shellcheck shell=bash
# Object storage: the recordings' endpoint and key pair.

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
