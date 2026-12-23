# The flows engine of v0.12.27, as released. make-image.sh sets the build context: core/flows and
# behavior of that commit. The steps are those of that commit's core/flows/Dockerfile.
FROM python:3.12-slim@sha256:78387bc3881b8273120a12ebe6c1ab22b018ccc2c9adf565ae1ac9b536e184ea
WORKDIR /app
RUN pip install --no-cache-dir --no-deps \
    "annotated-doc==0.0.5" "annotated-types==0.8.0" "anyio==4.15.1" "click==8.5.0" "fastapi==0.141.1" \
    "greenlet==3.5.5" "h11==0.16.0" "idna==3.19" "psycopg[binary]==3.3.5" "psycopg-binary==3.3.5" \
    "pydantic==2.13.5" "pydantic_core==2.46.5" "sqlalchemy==2.0.52" "starlette==1.6.0" \
    "typing-inspection==0.4.4" "typing_extensions==4.16.0" "uvicorn==0.52.4"
COPY core/flows/schema.sql ./schema.sql
COPY core/flows/mcp.tools.v1.json ./mcp.tools.v1.json
COPY core/flows/src ./src
COPY behavior /behavior
ENV PYTHONPATH=/app/src \
    VEXA_BEHAVIOR_DIR=/behavior-private
WORKDIR /app/src
CMD ["python", "-m", "flows_worker"]
