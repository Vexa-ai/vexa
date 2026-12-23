#!/usr/bin/env bash
# =============================================================================
# carve/manifest.sh — the SINGLE SOURCE OF TRUTH for the open-core carve.
# Read by both seed.sh (one-time full-history seed) and sync.sh (incremental PR).
# Editing this file is how you change "what gets contributed" — nowhere else.
# =============================================================================

# Source monorepo + the source branch to carve from
export MONO="${MONO:-/home/dima/vexa-0.12}"
export SRC_BRANCH="${SRC_BRANCH:-0.12}"

# Published open-core repo (local clone) + its GitHub remote
export CARVE="${CARVE:-/home/dima/vexa-core}"
export CARVE_REMOTE="${CARVE_REMOTE:-https://github.com/Vexa-ai/vexa-core.git}"

# --- INCLUDE: the open-core allowlist (paths relative to MONO) ---------------
# meetings = the meeting services (its hosted dashboard and browser extension are not listed);
# brain = the state core; core = the agent side; meetings/shared/deploy/compose = the self-host stack;
# clients/terminal = the reference workbench UI; shared/docs/docs = Mintlify site.
export CARVE_INCLUDE=(
  core
  brain
  meetings/README.md
  meetings/bot
  meetings/clients/mcp
  meetings/desktop
  meetings/gateway
  meetings/identity
  meetings/meeting-api
  meetings/runtime
  meetings/shared
  meetings/transcription
  # the deployment files whole (meetings/shared/deploy, and what is left in deploy/): compose, helm, lite, bin.
  # carving only compose+transcription was a mistake — the chart and the single-container image
  # are part of the contribution.
  deploy
  Makefile
  clients/terminal
  meetings/clients/python
  behavior                # public behaviour showcase (queue/mail words) baked into the flows image; core/flows reads it
  # meetings/clients/transcript-rendering: shared transcript state library (published as
  # @vexaai/transcript-rendering, dist/ tracked). meetings/shared/checks/eval/mixed-ui serves its
  # dist at runtime and its test suite lstat()s the path — absent from
  # the carve, `pnpm test` fails in vexa-core (v0.12.26 train, run 33667209852).
  meetings/clients/transcript-rendering
  shared/docs/docs
  package.json
  pnpm-workspace.yaml
  pnpm-lock.yaml
  turbo.json
  tsconfig.base.json
  README.md
  # .github/SECURITY.md, .github/security-insights.yml and shared/docs/security/ are GOVERNANCE-OWNED by vexa-core
  # (ADR-0025 §1: home = vexa-core, changes originate there and back-sync). Replaying the
  # mono copies clobbered vexa-core-side edits — e.g. a maintainer entry in
  # .github/security-insights.yml (vexa-core#37). Left out of INCLUDE so sync.sh never touches them.
  shared/docs/calm
  .gitignore
  .dockerignore
)

# --- EXCLUDE: sub-paths purged even though under an INCLUDE root --------------
# ONLY human+AI-APPROVED removals live here (see carve/propose.sh → PROPOSAL.md).
# NOTE: eval/ dirs are NOT blanket-excluded — the deterministic counting-fixture
# system (meetings/shared/checks/eval/COUNTING-FIXTURES.md + counting_*.py + replay-fixture)
# is a reusable e2e asset that seeds downstream module fixtures. Individual
# personal-infra files are surfaced by propose.sh for per-file sign-off, not
# auto-dropped here.
export CARVE_EXCLUDE=(
  # [approved A] personal-infra runbooks (ssh bbb / /home/dima rig) — no external value
  meetings/shared/checks/eval/BASELINE.md
  meetings/shared/checks/eval/src/read-redis-transcript.mjs
  meetings/bot/eval/README.md
  # [approved B] local-rig driver: reads /home/dima/.env.local (personal rig path) — personal-infra, no external value
  meetings/shared/checks/eval/src/counting_replay.py
)

# --- FLAG: patterns that mark a candidate file as "needs human+AI review" -----
# propose.sh classifies any candidate matching these as FLAG (sanitize-or-drop),
# never auto-removing. The human approves: sanitize (keep) or add to CARVE_EXCLUDE.
# High-signal only: personal paths/hosts, internal hostnames, refs to dropped dirs.
# Deliberately NOT flagging 127.0.0.1/0.0.0.0/169.254/private-CIDR bind+test IPs (legit).
export CARVE_FLAG_PATTERNS='/home/dima|ssh bbb|\.env\.local|transcription\.vexa\.ai|clients/dashboard'

# --- Identity normalization (placeholder authors → real identities) ----------
export CARVE_MAILMAP="$MONO/carve/mailmap.txt"

# --- Carve-owned override files (copied over the mono's after materialize) ---
# Each line: "<override-file-under-carve/overrides/>  <dest-path-in-carve>"
export CARVE_OVERRIDES=(
  bot-eval-README.md:meetings/bot/eval/README.md
  # De-robot the Vexum surface (vexa-platform#239): docs.core.vexa.ai stays up for
  # humans, invisible to robots. These four files + the docs.json seo transform in
  # transform.sh are PROJECTION-ONLY — they must never appear in the mono's shared/docs/docs
  # (they would noindex docs.vexa.ai).
  "docs-robots.txt:shared/docs/docs/robots.txt"          # Disallow: / (replaces generated allow-all)
  "docs-sitemap.xml:shared/docs/docs/sitemap.xml"        # empty urlset (replaces 51-URL generated map)
  "docs-llms.txt:shared/docs/docs/llms.txt"              # Vexum-scoped stub → canonical docs.vexa.ai
  "docs-llms-full.txt:shared/docs/docs/llms-full.txt"    # same stub (generated one is the full 555KB dup)
)

# --- Deterministic transforms applied after materialize ----------------------
# Hook: carve/transform.sh runs in the carve working dir each seed/sync.
export CARVE_TRANSFORM="$MONO/carve/transform.sh"

# shared/docs/docs is fully git-tracked in the mono — docs flow through git history like
# everything else (authorship preserved; uncommitted local edits can no longer leak
# into a carve). The worktree mode (=1) remains only as a manual escape hatch.
export CARVE_DOCS_FROM_WORKTREE="${CARVE_DOCS_FROM_WORKTREE:-0}"
