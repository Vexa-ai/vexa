# shared/deploy/Dockerfile · one image: brain-api (default; the worker is a thread inside it), brain-migrate, brain-verify.
# Build from the repository top, with brain/ as the context:  docker build -f brain/shared/deploy/Dockerfile --build-arg BRAIN_BUILD=<label> -t brain:<label> brain/
# The packages come from shared/deploy/uv.lock, hashes checked; uv resolves the venv in the first stage and is not in the final image.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS packages
RUN pip install --no-cache-dir uv==0.13.4
COPY shared/deploy/pyproject.toml shared/deploy/uv.lock /src/
RUN UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --project /src --frozen --no-install-project --no-dev --no-cache

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
RUN apt-get update -o Acquire::http::AllowRedirect=false && apt-get install -o Acquire::http::AllowRedirect=false -y --no-install-recommends postgresql-client \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --create-home brain
COPY --from=packages /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /app
COPY core/api/ core/api/
COPY core/sql/ core/sql/
COPY core/bootstrap.sql core/bootstrap.sql
COPY shared/deploy/run/ shared/deploy/run/
COPY shared/deploy/sql/ shared/deploy/sql/
COPY shared/deploy/migrations/ shared/deploy/migrations/
COPY shared/deploy/signin/ shared/deploy/signin/
COPY shared/deploy/stepup/ shared/deploy/stepup/
# SCHEMA_PENDING is there only while a step has no number; with it in the image, migrate refuses to run
COPY shared/deploy/SCHEMA_SEQ shared/deploy/SCHEMA_PENDING* shared/deploy/
COPY shared/deploy/SCHEMA_SQL shared/deploy/SCHEMA_SQL
# the closed core and its seal: the image does not build from a tree in which any byte of the core differs from core.seal.json, or
# whose served doors, contract or product words disagree (shared/checks/gates/seal check: core-bytes first, then contract-version,
# contract-conformance both ways, words). The core seal covers these files too, so they are copied for the check.
COPY shared/contracts/README.md shared/contracts/
COPY shared/contracts/agent-jobs.v1/ shared/contracts/agent-jobs.v1/
COPY shared/contracts/api.v1/ shared/contracts/api.v1/
COPY shared/contracts/automation.v1/ shared/contracts/automation.v1/
COPY shared/contracts/broker.v1/ shared/contracts/broker.v1/
COPY shared/contracts/inference.v1/ shared/contracts/inference.v1/
COPY shared/contracts/kind.v1/ shared/contracts/kind.v1/
COPY shared/contracts/limits.v1/ shared/contracts/limits.v1/
COPY shared/contracts/mapping.v1/ shared/contracts/mapping.v1/
COPY shared/contracts/predicate.v1/ shared/contracts/predicate.v1/
COPY shared/contracts/record.v1/ shared/contracts/record.v1/
COPY shared/contracts/sql.v1/ shared/contracts/sql.v1/
COPY shared/contracts/toolstep.v1/ shared/contracts/toolstep.v1/
COPY shared/contracts/worker.v1/ shared/contracts/worker.v1/
COPY core/install.sh core/build-schema.sh core/
COPY shared/checks/ shared/checks/
COPY shared/deploy/Dockerfile shared/deploy/pyproject.toml shared/deploy/uv.lock shared/deploy/
COPY shared/deploy/proofs/imagecheck.sh shared/deploy/proofs/loadloop.py shared/deploy/proofs/
RUN SEAL_IN_IMAGE=1 python shared/checks/gates/seal check
RUN PYTHONPATH=core/api python -B -c "import agent.start"
# STAND ONLY: the bootstrap stand-in (fixture core-company, its `root` is "all"); loaded only when BOOTSTRAP_FIXTURE=1
COPY shared/stand/fixtures/core-company/ shared/stand/fixtures/core-company/
ARG BRAIN_BUILD=dev
# PROOF ONLY (shared/deploy/proofs/ops.sh): TEST_STEP=5 bakes shared/deploy/proofs/test/migrations/5.sql in as step 5. Empty for every real image.
ARG TEST_STEP=
COPY shared/deploy/proofs/test/ shared/deploy/proofs/test/
RUN if [ -n "$TEST_STEP" ]; then cp shared/deploy/proofs/test/migrations/$TEST_STEP.sql shared/deploy/migrations/ && echo $TEST_STEP > shared/deploy/SCHEMA_SEQ; fi
RUN sha256sum core/sql/[0-9]*.sql | sha256sum | cut -c1-16 > shared/deploy/SQL_SHA && chmod +x shared/deploy/run/* shared/checks/gates/* \
 && if [ -n "$TEST_STEP" ]; then sed -i "1i -- from_sql: $(cat shared/deploy/SQL_SHA)" shared/deploy/migrations/$TEST_STEP.sql; fi
ENV BRAIN_BUILD=$BRAIN_BUILD BIND_HOST=0.0.0.0 API_PORT=8080 PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8080
ENTRYPOINT ["/app/shared/deploy/run/entry"]
CMD ["api"]
