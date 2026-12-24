#!/usr/bin/env bash
# Stop the start of an installation that comes from a release with MinIO (0.12, 0.13.0, 0.13.1) before the new, empty
# storage is made: its recordings are in the MinIO volume and would answer 500 until they are copied.
#
#   old-install.sh <.env> <MinIO's volume> <the new storage's volume> <the command that copies> <the start command>
#
# Both Makefiles run it before their first container starts. It stops only while the new volume does not exist: an
# installation that ran a release with the new storage already had its choice. Recordings kept in an S3 of your own
# are not in either volume, so they stop nothing. OLD_RECORDINGS=leave starts without the copy.
#
# DATABASE_VOLUME (Compose): with that volume there, a DB_PASSWORD that is published in this repository stops too,
# with the command that changes it. Postgres refuses it anyway, but only after other services have started.
set -uo pipefail
env_file="$1" old="$2" new="$3" copy="$4" start="$5"
value() { grep -E "^$1=" "$env_file" 2>/dev/null | head -1 | cut -d= -f2- | sed -E 's/[[:space:]]+#.*$//; s/[[:space:]]+$//'; }
volumes="$(docker volume ls -q)" || { echo "STOP: cannot list Docker's volumes." >&2; exit 1; }
there() { grep -qxF -- "$1" <<< "$volumes"; }
stopped=0

if [ -n "${DATABASE_VOLUME:-}" ] && there "$DATABASE_VOLUME"; then
  case "$(value DB_PASSWORD)" in
    postgres|password|vexa-internal-secret|lite-internal-secret|changeme|change-me|CHANGE-ME|default|secret)
      stopped=1
      echo "STOP: DB_PASSWORD in $env_file is a value published in the Vexa repository, and the database does not start with it."
      echo "  Give the database a new one (its data stays):"
      echo "      make -C meetings/shared/deploy/compose rotate-db-password";;
  esac
fi

own_s3() {
  [ -z "$(value S3_ENDPOINT)" ] || return 0
  case "$(value MINIO_ENDPOINT)" in ""|minio:*|minio|storage:*|storage) return 1;; esac
}
if [ "${OLD_RECORDINGS:-}" != leave ] && there "$old" && ! there "$new" && ! own_s3; then
  stopped=1
  echo "STOP: this installation kept its recordings in MinIO (volume '$old'). This release stores recordings in a new, empty volume"
  echo "  ('$new'), so the old ones would not play. Nothing was started or changed in either volume."
  echo "  Copy them first; the old volume is only read:"
  echo "      $copy"
  echo "  If MinIO's container is gone, add LEGACY_MINIO_IMAGE=<its image, such as minio/minio:latest>."
  case "$(value MINIO_ENDPOINT)" in minio:*|minio) echo "  Then set MINIO_ENDPOINT=storage:9000 in $env_file.";; esac
  echo "  To start without them: $start OLD_RECORDINGS=leave"
  echo "  Guide: https://docs.vexa.ai/upgrade-from-minio"
fi
exit "$stopped"
