# =============================================================================
# Vexa open-core — top-level deploy entrypoint (Docker Compose)
# =============================================================================
.PHONY: all up calls dev down destroy bot lite probe bank-profile login check help

SURFACE ?= compose

help:
	@echo "Vexa deploy:"
	@echo "  make all   full Docker Compose stack from the PUBLISHED images (bot included — pulled)"
	@echo "  make calls full stack with calls on its own LiveKit server (CALLS_HOST=<name behind your TLS proxy>)"
	@echo "  make dev   full stack built from THIS checkout, tagged :dev (contributors)"
	@echo "  make bot   build the meeting bot from source into vexa/vexa-bot:dev (dev path)"
	@echo "  make lite  single-container Vexa Lite from the published image"
	@echo "  make probe full-journey smoke probe of a RUNNING install (SURFACE=compose|lite|helm)"
	@echo "  make bank-profile the restricted reference environment, a release gate (IMAGE_TAG=<tag>; needs a large Docker host)"
	@echo "  make login provision an authenticated-bot session (sign in once; uploads to userdata storage)"
	@echo "  make down  stop the compose stack; its data stays"
	@echo "  make destroy DESTROY=yes  remove the compose stack with its database, recordings, Redis data and its bots' containers"
	@echo "  make check whether the tree is sound: a few seconds, nothing is started"

check:               ## every fast check of the tree — see shared/checks
	@shared/checks/check

all up:              ## full compose stack
	@$(MAKE) --no-print-directory -C meetings/shared/deploy/compose up

calls:               ## full compose stack with calls: see shared/docs/docs/how-to/calls.mdx
	@$(MAKE) --no-print-directory -C meetings/shared/deploy/compose calls CALLS_HOST="$(CALLS_HOST)" CALLS_IP="$(CALLS_IP)"

lite:                ## single-container Vexa Lite (provision + run + verify) — see meetings/shared/deploy/lite
	@$(MAKE) --no-print-directory -C meetings/shared/deploy/lite all

dev:                 ## full stack built from this checkout (:dev tags — never shadows published v012)
	@$(MAKE) --no-print-directory -C meetings/shared/deploy/compose dev

bot:                 ## build the meeting bot from source → vexa/vexa-bot:dev (dev path; install pulls the published bot)
	@$(MAKE) --no-print-directory -C meetings/shared/deploy/compose bot

probe:               ## full-journey smoke probe (spawn→…→stop + log sweep) of a running install — see meetings/shared/deploy/$(SURFACE)/probe.sh
	@./meetings/shared/deploy/$(SURFACE)/probe.sh

bank-profile:        ## bank-ready gate: kind + Calico + PSA restricted/restricted-v2 + egress allowlist + corp CA — see meetings/shared/deploy/helm/tests/hardened-cluster
	@./meetings/shared/deploy/helm/tests/hardened-cluster/run.sh all

login:               ## provision an authenticated-bot session — sign in once, persist it (docs: /authenticated-bots)
	@pnpm --filter @vexa/remote-browser login

down:                ## stop the compose stack
	@$(MAKE) --no-print-directory -C meetings/shared/deploy/compose down

destroy:             ## remove the compose stack, its data volumes and its meeting bots' containers; refuses without DESTROY=yes
	@DESTROY="$(DESTROY)" sh meetings/runtime/remove-stack-bots.sh "$(abspath meetings/shared/deploy/compose)"
	@$(MAKE) --no-print-directory -C meetings/shared/deploy/compose destroy
