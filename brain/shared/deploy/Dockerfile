# shared/deploy/Dockerfile · one image: brain-api (default; the worker is a thread inside it), brain-migrate, brain-verify.
# Build from the repository top, with brain/ as the context:  docker build -f brain/shared/deploy/Dockerfile --build-arg BRAIN_BUILD=<label> -t brain:<label> brain/
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir psycopg==3.3.9 psycopg-binary==3.3.9 psycopg-pool==3.3.3 cryptography==51.0.1 Pillow==13.0.0 \
 && useradd --uid 10001 --create-home brain
WORKDIR /app
COPY core/api/ core/api/
COPY core/sql/ core/sql/
COPY core/bootstrap.sql core/bootstrap.sql
COPY shared/deploy/bin/ shared/deploy/bin/
COPY shared/deploy/sql/ shared/deploy/sql/
COPY shared/deploy/migrations/ shared/deploy/migrations/
COPY shared/deploy/signin/ shared/deploy/signin/
COPY shared/deploy/stepup/ shared/deploy/stepup/
# SCHEMA_PENDING is there only while a step has no number; with it in the image, migrate refuses to run
COPY shared/deploy/SCHEMA_SEQ shared/deploy/SCHEMA_PENDING* shared/deploy/
COPY shared/deploy/SCHEMA_SQL shared/deploy/SCHEMA_SQL
# the closed core and its seal: the image does not build from a tree in which any byte of the core differs from core.seal.json, or
# whose served doors, contract or product words disagree (shared/deploy/bin/seal check: core-bytes first, then contract-version,
# contract-conformance both ways, words). The core seal covers these files too, so they are copied for the check.
COPY shared/contracts/README.md shared/contracts/
COPY shared/contracts/api.v1/ shared/contracts/api.v1/
COPY shared/contracts/automation.v1/ shared/contracts/automation.v1/
COPY shared/contracts/broker.v1/ shared/contracts/broker.v1/
COPY shared/contracts/kind.v1/ shared/contracts/kind.v1/
COPY shared/contracts/limits.v1/ shared/contracts/limits.v1/
COPY shared/contracts/mapping.v1/ shared/contracts/mapping.v1/
COPY shared/contracts/predicate.v1/ shared/contracts/predicate.v1/
COPY shared/contracts/record.v1/ shared/contracts/record.v1/
COPY shared/contracts/sql.v1/ shared/contracts/sql.v1/
COPY shared/contracts/toolstep.v1/ shared/contracts/toolstep.v1/
COPY shared/contracts/worker.v1/ shared/contracts/worker.v1/
COPY core/install.sh core/build-schema.sh core/
COPY contracts.seal.json core.seal.json broker.seal.json schema.seal.json ./
COPY shared/checks shared/checks
COPY shared/deploy/seal/ shared/deploy/seal/
COPY shared/deploy/Dockerfile shared/deploy/imagecheck.sh shared/deploy/
RUN SEAL_IN_IMAGE=1 python shared/deploy/bin/seal check
# STAND ONLY: the bootstrap stand-in (fixture core-company, its `root` is "all"); loaded only when BOOTSTRAP_FIXTURE=1
COPY shared/fixtures/core-company/ shared/fixtures/core-company/
ARG BRAIN_BUILD=dev
# PROOF ONLY (shared/deploy/ops.sh): TEST_STEP=5 bakes shared/deploy/test/migrations/5.sql in as step 5. Empty for every real image.
ARG TEST_STEP=
COPY shared/deploy/test/ shared/deploy/test/
RUN if [ -n "$TEST_STEP" ]; then cp shared/deploy/test/migrations/$TEST_STEP.sql shared/deploy/migrations/ && echo $TEST_STEP > shared/deploy/SCHEMA_SEQ; fi
RUN sha256sum core/sql/[0-9]*.sql | sha256sum | cut -c1-16 > shared/deploy/SQL_SHA && chmod +x shared/deploy/bin/* \
 && if [ -n "$TEST_STEP" ]; then sed -i "1i -- from_sql: $(cat shared/deploy/SQL_SHA)" shared/deploy/migrations/$TEST_STEP.sql; fi
ENV BRAIN_BUILD=$BRAIN_BUILD BIND_HOST=0.0.0.0 API_PORT=8080 PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8080
ENTRYPOINT ["/app/shared/deploy/bin/entry"]
CMD ["api"]
