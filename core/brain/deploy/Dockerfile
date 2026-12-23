# deploy/Dockerfile · one image: brain-api (default; the worker is a thread inside it), brain-migrate, brain-verify.
# Build from the repository top, with core/brain/ as the context:  docker build -f core/brain/deploy/Dockerfile --build-arg BRAIN_BUILD=<label> -t brain:<label> core/brain/
# The packages come from deploy/uv.lock, hashes checked; uv resolves the venv in the first stage and is not in the final image.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS packages
RUN pip install --no-cache-dir uv==0.13.4
COPY deploy/pyproject.toml deploy/uv.lock /src/
RUN UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --project /src --frozen --no-install-project --no-dev --no-cache

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --create-home brain
COPY --from=packages /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /app
COPY core/api/ core/api/
COPY core/sql/ core/sql/
COPY core/bootstrap.sql core/bootstrap.sql
COPY deploy/bin/ deploy/bin/
COPY deploy/sql/ deploy/sql/
COPY deploy/migrations/ deploy/migrations/
COPY deploy/signin/ deploy/signin/
COPY deploy/stepup/ deploy/stepup/
# SCHEMA_PENDING is there only while a step has no number; with it in the image, migrate refuses to run
COPY deploy/SCHEMA_SEQ deploy/SCHEMA_PENDING* deploy/
COPY deploy/SCHEMA_SQL deploy/SCHEMA_SQL
# the closed core and its seal: the image does not build from a tree in which any byte of the core differs from core.seal.json, or
# whose served doors, contract or product words disagree (deploy/bin/seal check: core-bytes first, then contract-version,
# contract-conformance both ways, words). The core seal covers these files too, so they are copied for the check.
COPY core/contracts/ core/contracts/
COPY core/install.sh core/build-schema.sh core/
COPY contracts.seal.json core.seal.json broker.seal.json schema.seal.json check ./
COPY deploy/seal/ deploy/seal/
COPY deploy/Dockerfile deploy/pyproject.toml deploy/uv.lock deploy/imagecheck.sh deploy/
RUN SEAL_IN_IMAGE=1 python deploy/bin/seal check
RUN PYTHONPATH=core/api python -B -c "import agent.start"
# STAND ONLY: the bootstrap stand-in (fixture core-company, its `root` is "all"); loaded only when BOOTSTRAP_FIXTURE=1
COPY fixtures/core-company/ fixtures/core-company/
ARG BRAIN_BUILD=dev
# PROOF ONLY (deploy/ops.sh): TEST_STEP=5 bakes deploy/test/migrations/5.sql in as step 5. Empty for every real image.
ARG TEST_STEP=
COPY deploy/test/ deploy/test/
RUN if [ -n "$TEST_STEP" ]; then cp deploy/test/migrations/$TEST_STEP.sql deploy/migrations/ && echo $TEST_STEP > deploy/SCHEMA_SEQ; fi
RUN sha256sum core/sql/[0-9]*.sql | sha256sum | cut -c1-16 > deploy/SQL_SHA && chmod +x deploy/bin/* \
 && if [ -n "$TEST_STEP" ]; then sed -i "1i -- from_sql: $(cat deploy/SQL_SHA)" deploy/migrations/$TEST_STEP.sql; fi
ENV BRAIN_BUILD=$BRAIN_BUILD BIND_HOST=0.0.0.0 API_PORT=8080 PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8080
ENTRYPOINT ["/app/deploy/bin/entry"]
CMD ["api"]
