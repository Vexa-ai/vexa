# syntax=docker/dockerfile:1.27@sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e
# Gateway — the production edge: auth · routing · /ws fan-out.
#
# BUILD CONTEXT: THE REPOSITORY ROOT (root .dockerignore keeps it light), like meeting-api and
# agent-api. It was this service's own directory until the edge stopped owning its route table:
# `route_table/manifest.py` assembles the table from each domain's `routes.v1.json`, read BY PATH at
# import, so the image must carry the manifests of the domains it fronts — and a narrow context
# cannot reach them. Same reason meeting-api builds from the root and COPYs the five sealed
# contract files it loads. A missing manifest is not a degraded gateway: the process refuses to
# start, which is correct and is exactly how this was found (compose stack, gateway unhealthy).
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

# uv via PyPI (ghcr.io is unreachable in this build env) — pinned for deterministic resolves.
RUN pip install --no-cache-dir uv==0.13.4

ENV UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH=/opt/venv/bin:$PATH

WORKDIR /app

# 1) Resolve + install the pinned dependency set from the lockfile (no project — package=false).
COPY meetings/gateway/pyproject.toml meetings/gateway/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev --group production

# 2) The package and the shared library beside it (/app is on PYTHONPATH; neither is pip-installed).
COPY --exclude=**/tests meetings/gateway/vexa_gateway ./vexa_gateway
COPY meetings/shared/library/vexa_shared ./vexa_shared

# 3) THE ROUTE MANIFESTS OF THE DOMAINS THIS EDGE FRONTS. Kept at their repo-relative paths so
#    `_repo_root()` there — which walks up for meetings/gateway + meetings rather than
#    counting parents — resolves them exactly as it does in a checkout. One file per domain, listed
#    rather than globbed, for the same reason `manifest_paths()` is a map: a glob would silently
#    miss one whose service moved. A domain that adds a route changes only its own file here.
COPY meetings/gateway/vexa_gateway/routes.v1.json ./meetings/gateway/vexa_gateway/routes.v1.json
COPY meetings/meeting-api/routes.v1.json                 ./meetings/meeting-api/routes.v1.json
COPY meetings/clients/mcp/routes.v1.json    ./meetings/clients/mcp/routes.v1.json
COPY meetings/identity/routes.v1.json                 ./meetings/identity/routes.v1.json
COPY core/agent/routes.v1.json                    ./core/agent/routes.v1.json
COPY core/crm/routes.v1.json                      ./core/crm/routes.v1.json
COPY core/account/routes.v1.json                  ./core/account/routes.v1.json

# An unprivileged user runs the service: it writes nothing outside /tmp, and reads its mounted keys
# through the group the deploy surfaces give it (compose's key one-shot, the chart's fsGroup).
RUN groupadd --system --gid 10001 vexa \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin vexa
USER 10001:10001

EXPOSE 8000
# python -m vexa_gateway → uvicorn vexa_gateway.adapters:app (HOST/PORT from env).
CMD ["python", "-m", "vexa_gateway"]
