#!/usr/bin/env bash
# Stop the start of an installation that comes from an older release while its .env or its volumes would keep
# something old alive. Each stop names the line to change or the command to run; all of them are printed together.
#
#   old-install.sh <.env> <MinIO's volume> <the new storage's volume> <the command that copies> <the start command>
#
# Both Makefiles run it before their first container starts. It looks at:
#   images       IMAGE_TAG, and in Compose BROWSER_IMAGE, naming one of our images from before 0.14: this release would
#                run them with its own settings, and an old bot's words are dropped without an error.
#                An image of your own name is not looked at.
#   secrets      a value published in this repository, which the services refuse or, for Lite's dashboard, would use.
#   recordings   in MinIO's volume (0.12, 0.13.0, 0.13.1), and the new storage not made yet. Recordings in an S3 of
#                your own stop nothing. OLD_RECORDINGS=leave starts without the copy.
#
# It also names, and goes on, the lines that do nothing any more: a setting with a new name (Compose; not when the new
# one is set) and the settings of the agent, its models and its mail.
#
# Compose sets DATABASE_VOLUME. With that volume there a published DB_PASSWORD stops too: Postgres refuses it anyway,
# but only after other services have started. Compose also takes a setting from the shell before the one in .env.
set -uo pipefail
env_file="$1" old="$2" new="$3" copy="$4" start="$5"
value() { grep -E "^$1=" "$env_file" 2>/dev/null | head -1 | cut -d= -f2- | sed -E 's/[[:space:]]+#.*$//; s/[[:space:]]+$//'; }
volumes="$(docker volume ls -q)" || { echo "STOP: cannot list Docker's volumes." >&2; exit 1; }
there() { grep -qxF -- "$1" <<< "$volumes"; }
stopped=0
compose="${DATABASE_VOLUME:-}"

# What the release of this checkout is called: the tag in Compose's template.
release="$(sed -n 's/^IMAGE_TAG=//p' "$(dirname "$0")/../compose/.env.example" | head -1)"
old_tag() {
  [ "$1" != "$release" ] || return 1
  [[ "$1" =~ ^v012$|^v?0\.([0-9]|1[0-3])([.-]|$) ]]
}
image_stop() {  # image_stop <key> <value> <what to set>
  stopped=1
  echo "STOP: $1=$2 names a Vexa image from before 0.14. This release would run it with its own settings: an old"
  echo "  bot, for one, joins the meeting and none of its words are kept."
  echo "  In $env_file set: $1=$3"
}
tag="$(value IMAGE_TAG)" bot=""
if [ -n "$compose" ]; then
  tag="${IMAGE_TAG:-$tag}" bot="${BROWSER_IMAGE:-$(value BROWSER_IMAGE)}"
fi
if old_tag "$tag"; then image_stop IMAGE_TAG "$tag" "$release"; fi
case "${bot#docker.io/}" in
  *'$'*) ;;                                      # it follows IMAGE_TAG
  vexaai/*)
    bot_tag="${bot%@*}"; bot_tag="${bot_tag##*:}"
    # vexa-bot's :dev and :latest on Docker Hub, and an image with no tag, are the 0.10 bot. One named by its
    # digest alone does not say its release, so the start asks for the tag in front of the digest.
    case "$bot_tag" in dev|latest) bot_tag=v012;; */*) [[ "$bot" == *@* ]] && bot_tag=digest || bot_tag=v012;; esac
    if [ "$bot_tag" = digest ]; then
      stopped=1
      echo "STOP: BROWSER_IMAGE=$bot names a Vexa image by its digest alone, which does not say its release, and an"
      echo "  image from before 0.14 would run with this release's settings: an old bot joins and none of its words are kept."
      pinned="${bot#docker.io/}"
      echo "  In $env_file set: BROWSER_IMAGE=${pinned%%@*}:<its tag>@${pinned#*@}"
    elif old_tag "$bot_tag"; then image_stop BROWSER_IMAGE "$bot" 'vexaai/vexa-bot:${IMAGE_TAG}'; fi;;
esac

for key in INTERNAL_API_SECRET NEXTAUTH_SECRET; do
  case "$(value "$key")" in
    vexa-internal-secret|lite-internal-secret|dev-nextauth-secret|vexa-dev-nextauth-secret|vexa-dev-secret|changeme|change-me|CHANGE-ME|default|secret)
      stopped=1
      echo "STOP: $key in $env_file is a value published in the Vexa repository: anyone can sign with it."
      echo "  Empty the line ($key=); the next start makes a value of its own.";;
  esac
done

if [ -n "$compose" ] && there "$compose"; then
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
  echo "  Copy them first; the copy writes and deletes nothing in the old volume:"
  echo "      $copy"
  echo "  If MinIO's container is gone, add LEGACY_MINIO_IMAGE=<its image, such as minio/minio:latest>."
  case "$(value MINIO_ENDPOINT)" in minio:*|minio) echo "  Then set MINIO_ENDPOINT=storage:9000 in $env_file.";; esac
  echo "  To start without them: $start OLD_RECORDINGS=leave"
  echo "  Guide: https://docs.vexa.ai/upgrade-from-minio"
fi
renamed() {  # renamed <old> <new> <what holds until the new one is set>
  if [ -n "$(value "$1")" ] && [ -z "$(value "$2")" ]; then echo "NOTE: $1 is now $2: $3"; fi
}
if [ -n "$compose" ]; then
  renamed TERMINAL_PORT DASHBOARD_PORT "until you set it, the web page is on port 13000."
  renamed DASHBOARD_URL NEXTAUTH_URL "until you set it, sign-in links and the return from Google or Microsoft lead to localhost."
  renamed DASHBOARD_PUBLIC_API_URL VEXA_PUBLIC_API_URL "until you set it, the web page calls the API and the live transcript at localhost."
  renamed DASHBOARD_PUBLIC_WS_URL VEXA_PUBLIC_API_URL "the live transcript's address is made from it."
  renamed DASHBOARD_ALLOW_REGISTRATIONS ALLOW_REGISTRATIONS "until you set ALLOW_REGISTRATIONS=true, nobody new can sign up."
  renamed TERMINAL_TRUSTED_PROXIES DASHBOARD_TRUSTED_PROXIES "until you set it, everybody behind your proxy counts as one client that asks for sign-in links."
  renamed TERMINAL_BOT_NAME DEFAULT_BOT_NAME "until you set it, bots are called Vexa."
fi
agent='AGENT|ANTHROPIC|CLAUDE_CODE|CODEX|OPENAI|OPENROUTER|HOST_CLAUDE|HOST_CODEX|LLM_SHIM|SEARXNG'
agent="$agent|VEXA_(AGENT|LLM|MODEL|CODEX|SEARCH|GRAPH|MAILPIT|MAIL_ADDR|MAIL_APP|MAIL_INBOX|MAIL_IMAP|FLOWS_MAIL|DISPATCH)"
left="$(sed -nE "s/^(($agent)_[A-Z0-9_]+|VEXA_RUNNER|VEXA_MAIL_ADDR|VEXA_MAIL_INBOX)=[^[:space:]#].*/\1/p" "$env_file" 2>/dev/null | sort -u | paste -sd, - | sed 's/,/, /g')"
[ -z "$left" ] || echo "NOTE: these left with the agent and do nothing now: $left"
exit "$stopped"
