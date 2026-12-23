# syntax=docker/dockerfile:1.27@sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e
# Meeting-api (v0.12 P4) — the unified modular-monolith control plane (lifecycle · bot_spawn ·
# collector · recordings). The entrypoint ALSO starts the background loops (segment consumer ·
# webhook retry-drain · scheduler tick / join-retry) alongside the HTTP app via the lifespan.
#
# Build context: the v0.12 carve root (compose `context: ../..`). Wider than the other three
# services because the service validates AT THE SEAM (P8): it loads the sealed invocation.v1 /
# lifecycle.v1 / webhook.v1 / runtime.v1 / schedule.v1 schemas BY PATH at import (walking up from
# the module to find `meetings/shared/contracts/...` and `meetings/shared/contracts/...`), so those frozen
# contract files must be vendored into the image alongside the package.
# uv is a build tool only: it resolves the venv in this stage (uv via PyPI, ghcr.io is unreachable in this
# build env; 0.13.4, past GHSA-hq85-5cpj-mr62) and never enters the final image.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS build
RUN pip install --no-cache-dir uv==0.13.4
ENV UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
COPY meetings/meeting-api/pyproject.toml meetings/meeting-api/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev --group production

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

# Finalized WebM duration/cues; stream-copy only, no re-encoding. The same RUN upgrades the base's
# Debian packages to their current security fixes (apt, libapt-pkg, zlib1g).
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH=/opt/venv/bin:$PATH

WORKDIR /app

COPY --from=build /opt/venv /opt/venv
COPY meetings/meeting-api/pyproject.toml meetings/meeting-api/uv.lock ./

# The package (/app on PYTHONPATH). Its tests stay out: the root .dockerignore names them.
COPY meetings/meeting-api/vexa_meeting_api ./vexa_meeting_api
COPY meetings/shared/library/vexa_shared ./vexa_shared

# The sealed contracts loaded BY PATH at import. Sources moved under core/ (the domains now live in
# core/); the in-image layout is UNCHANGED — placed under /app/ so the module walk-up
# (Path(__file__).resolve().parents → .../vexa_meeting_api/... → /app) still resolves
# `meetings/shared/contracts/...` and `meetings/shared/contracts/...`.
COPY meetings/shared/contracts/invocation.v1/invocation.schema.json   ./meetings/shared/contracts/invocation.v1/invocation.schema.json
# The bounds of what a hot rollout may change (bot_hot), read from the code that uses the values.
COPY meetings/bot/modules/join/src/join-policy.bounds.json         ./meetings/bot/modules/join/src/join-policy.bounds.json
COPY meetings/bot/hot/settings.bounds.json            ./meetings/bot/hot/settings.bounds.json
COPY meetings/shared/contracts/bot-hot.v1/bot-hot.schema.json         ./meetings/shared/contracts/bot-hot.v1/bot-hot.schema.json
COPY meetings/shared/contracts/lifecycle.v1/lifecycle.schema.json     ./meetings/shared/contracts/lifecycle.v1/lifecycle.schema.json
COPY meetings/shared/contracts/webhook.v1/webhook.schema.json         ./meetings/shared/contracts/webhook.v1/webhook.schema.json
COPY meetings/shared/contracts/transcription-language.v1/catalog.json ./meetings/shared/contracts/transcription-language.v1/catalog.json
COPY meetings/shared/contracts/runtime.v1/runtime.schema.json          ./meetings/shared/contracts/runtime.v1/runtime.schema.json
COPY meetings/shared/contracts/schedule.v1/schedule.schema.json        ./meetings/shared/contracts/schedule.v1/schedule.schema.json
# The meetings domain's route manifest: route_scopes.py reads, per route, the key scopes of the
# edge rows that reach it, from the same walk-up.
COPY meetings/meeting-api/routes.v1.json                                   ./meetings/meeting-api/routes.v1.json
# The meetings domain's MCP tool manifest, served at /.well-known/mcp-tools.json (same walk-up).
COPY meetings/meeting-api/mcp.tools.v1.json                                ./meetings/meeting-api/mcp.tools.v1.json

# An unprivileged user runs the service: it writes nothing outside /tmp, and reads its mounted keys
# through the group the deploy surfaces give it (compose's key one-shot, the chart's fsGroup).
RUN groupadd --system --gid 10001 vexa \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin vexa
USER 10001:10001

EXPOSE 8080
# python -m vexa_meeting_api → create_app(real adapters) + the lifespan-driven background loops.
CMD ["python", "-m", "vexa_meeting_api"]
