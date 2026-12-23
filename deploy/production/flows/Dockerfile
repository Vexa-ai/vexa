# The flows engine of v0.12.27, as released. make-image.sh sets the build context: core/flows and
# behavior of that commit. The steps are those of that commit's core/flows/Dockerfile.
# The packages come from the uv.lock beside this file, hashes checked; uv is only in the first stage.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS packages
RUN pip install --no-cache-dir uv==0.13.4
COPY pyproject.toml uv.lock /src/
RUN UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --project /src --frozen --no-install-project --no-dev --no-cache

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
WORKDIR /app
COPY --from=packages /opt/venv /opt/venv
COPY core/flows/schema.sql ./schema.sql
COPY core/flows/mcp.tools.v1.json ./mcp.tools.v1.json
COPY core/flows/src ./src
COPY behavior /behavior
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app/src \
    VEXA_BEHAVIOR_DIR=/behavior-private
WORKDIR /app/src
CMD ["python", "-m", "flows_worker"]
