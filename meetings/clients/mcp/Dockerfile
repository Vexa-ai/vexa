# syntax=docker/dockerfile:1.27@sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e
# MCP service — the Model Context Protocol front for the Vexa PUBLIC API.
# Stateless: it only calls the gateway (GATEWAY_URL) with the caller's key; no DB, no redis.
# Build context: the repository root, for the library the meetings services share.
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
COPY meetings/clients/mcp/pyproject.toml meetings/clients/mcp/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev --group production

# 3) The shipped source (/app is on PYTHONPATH; the package is not pip-installed).
COPY meetings/clients/mcp/vexa_mcp ./vexa_mcp
COPY meetings/shared/library/vexa_shared ./vexa_shared

# An unprivileged user runs the service: it writes nothing outside /tmp, and reads its mounted keys
# through the group the deploy surfaces give it (compose's key one-shot, the chart's fsGroup).
RUN groupadd --system --gid 10001 vexa \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin vexa
USER 10001:10001

EXPOSE 8010
# python -m vexa_mcp → uvicorn over create_app() (GATEWAY_URL / HOST / PORT from env).
CMD ["python", "-m", "vexa_mcp"]
