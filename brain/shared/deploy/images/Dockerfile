# Of what is the image of the Brain made? One image: it makes the database or takes its next steps, and runs the API.
#   docker build -f brain/shared/deploy/images/Dockerfile --build-arg BRAIN_BUILD=<label> -t brain:<label> brain/      from the top of the repository
# The libraries come from uv.lock, hashes checked; uv puts them together in the first stage and is not in the image. No Package is in it.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS libraries
RUN pip install --no-cache-dir uv==0.13.4
COPY shared/deploy/images/pyproject.toml shared/deploy/images/uv.lock /src/
RUN UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --project /src --locked --no-install-project --no-dev --no-cache

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
# psql, and libpq, over which the API speaks to the database (shared/postgres)
RUN apt-get update -o Acquire::http::AllowRedirect=false && apt-get install -o Acquire::http::AllowRedirect=false -y --no-install-recommends postgresql-client \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --create-home brain
COPY --from=libraries /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /app
COPY core/api/ core/api/
COPY core/sql/ core/sql/
COPY core/move/ core/move/
COPY installer/ installer/
COPY shared/contracts/ shared/contracts/
COPY shared/postgres/ shared/postgres/
COPY shared/deploy/run/ shared/deploy/run/
# no image is made from a tree in which a contract changed and its mark did not
COPY shared/checks/sealed shared/checks/tree.py shared/checks/
# -B, here and below: /app holds the files of the commit and no other, so no compiled copies are left beside them
RUN python -B shared/checks/sealed
RUN python -B -c "import core.api.server.start"
ARG BRAIN_BUILD=dev
RUN chmod +x shared/deploy/run/*
# each thread would keep memory of its own, up to eight times for each core of the machine, and give it back late: with 1000 people on one page
# a copy with 256 MB was ended for it. Two for all together hold it at half of that
ENV BRAIN_BUILD=$BRAIN_BUILD PYTHONUNBUFFERED=1 MALLOC_ARENA_MAX=2
USER 10001
# as in core/api/server/start.py#PORTS/main, as in core/api/server/start.py#PORTS/pages, as in core/api/server/start.py#PORTS/confirm
EXPOSE 8080 8081 8082
ENTRYPOINT ["/app/shared/deploy/run/start"]
