# syntax=docker/dockerfile:1.27@sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e
# Identity: accounts, keys and sessions, and `POST /internal/validate`, which the Gateway asks for every
# request. It brings the identity and meeting tables up to date when it starts.
# Context: the repository root (what is sent is listed in Dockerfile.dockerignore).
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

# uv from PyPI, pinned so that every resolve is the same.
RUN pip install --no-cache-dir uv==0.13.4

ENV UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PATH=/opt/venv/bin:$PATH

WORKDIR /app

COPY meetings/identity/pyproject.toml meetings/identity/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev --group production

COPY meetings/identity/vexa_identity ./src/vexa_identity
COPY meetings/identity/admin_api ./src/admin_api
COPY meetings/shared/library/vexa_shared ./src/vexa_shared

# An unprivileged user runs the service: it writes nothing outside /tmp, and reads its mounted keys
# through the group the deploy surfaces give it (compose's key one-shot, the chart's fsGroup).
RUN groupadd --system --gid 10001 vexa \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin vexa
USER 10001:10001

EXPOSE 8001
CMD ["python", "-m", "vexa_identity"]
