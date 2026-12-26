# Build from the repository root, with BuildKit (the default builder):
#
#   docker build -f meetings/clients/dashboard/Dockerfile \
#     --build-arg VEXA_API_URL=http://<gateway-service>:<port> .
#
# VEXA_API_URL is required: the /b and /ws rewrites are baked into the build and
# must match the runtime VEXA_API_URL (docker-entrypoint.sh checks it is set).
# The build context is filtered by meetings/clients/dashboard/Dockerfile.dockerignore,
# which BuildKit uses instead of the repository-root .dockerignore.
# The release identity comes from meetings/shared/deploy/helm/charts/vexa/Chart.yaml appVersion
# (NEXT_PUBLIC_VEXA_OSS_VERSION, if passed, must equal it).

# Build stage
FROM node:22-trixie-slim@sha256:45721e27b64d8e502e2f73c1662ecc4ec1e21da6c750402cbff7b508b4e42298 AS builder

WORKDIR /workspace/meetings/clients/dashboard

# Copy transcript-rendering built package
COPY meetings/clients/transcript-rendering/package.json /workspace/meetings/clients/transcript-rendering/package.json
COPY meetings/clients/transcript-rendering/dist/ /workspace/meetings/clients/transcript-rendering/dist/

# Install the exact dependency graph committed with the dashboard. The package
# is copied to the same relative location expected by the manifests.
COPY meetings/clients/dashboard/package.json meetings/clients/dashboard/package-lock.json ./
COPY meetings/clients/dashboard/no-image-backend ./no-image-backend
RUN npm ci --ignore-scripts
# Ensure transcript-rendering is physically copied (not symlinked)
RUN rm -rf node_modules/@vexaai/transcript-rendering && \
    cp -r /workspace/meetings/clients/transcript-rendering node_modules/@vexaai/transcript-rendering

# Copy source code
COPY meetings/clients/dashboard/src ./src
COPY meetings/clients/dashboard/public ./public
COPY meetings/clients/dashboard/scripts ./scripts
COPY meetings/clients/dashboard/next.config.ts meetings/clients/dashboard/tsconfig.json meetings/clients/dashboard/postcss.config.mjs meetings/clients/dashboard/eslint.config.mjs ./
COPY meetings/clients/dashboard/components.json ./
COPY meetings/shared/deploy/helm/charts/vexa/Chart.yaml /repo/meetings/shared/deploy/helm/charts/vexa/Chart.yaml

# Version disclosure (NEXT_PUBLIC_VEXA_OSS_VERSION + RELEASE_DATE).
#
# The generator validates any env/build-arg override against the canonical
# VERSION and Chart.yaml copied above, then the assertion checks the compiled
# Next.js bundle. This prevents digest-retagged or stale-build dashboard images
# from silently displaying an older release identity.
ARG NEXT_PUBLIC_VEXA_OSS_VERSION
ARG NEXT_PUBLIC_VEXA_OSS_RELEASE_DATE
ARG VEXA_API_URL
RUN test -n "$VEXA_API_URL" || { echo "VEXA_API_URL build arg is required (see the top of this Dockerfile)" >&2; exit 1; }
ENV NEXT_PUBLIC_VEXA_OSS_VERSION=$NEXT_PUBLIC_VEXA_OSS_VERSION
ENV NEXT_PUBLIC_VEXA_OSS_RELEASE_DATE=$NEXT_PUBLIC_VEXA_OSS_RELEASE_DATE
ENV VEXA_API_URL=$VEXA_API_URL
ENV VEXA_REPO_ROOT=/repo

# Build application (npm prebuild → generate-release-version.js → next build)
RUN npm run build && npm run assert-release-version

# Production stage
FROM node:22-trixie-slim@sha256:45721e27b64d8e502e2f73c1662ecc4ec1e21da6c750402cbff7b508b4e42298 AS runner

WORKDIR /app

ENV NODE_ENV=production

# npm runs only while the image is made; its bundled packages stay out of the runtime.
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/bin/npm /usr/local/bin/npx
RUN groupadd --system --gid 1001 nodejs \
 && useradd --system --uid 1001 --gid 1001 --no-create-home --shell /usr/sbin/nologin nextjs

COPY --from=builder /workspace/meetings/clients/dashboard/public ./public
COPY --from=builder --chown=nextjs:nodejs /workspace/meetings/clients/dashboard/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /workspace/meetings/clients/dashboard/.next/static ./.next/static
COPY --chown=nextjs:nodejs meetings/clients/dashboard/docker-entrypoint.sh ./docker-entrypoint.sh
COPY --chown=nextjs:nodejs meetings/clients/dashboard/scripts/signin-link.mjs ./scripts/signin-link.mjs
COPY --chown=nextjs:nodejs meetings/clients/dashboard/src/lib/sign-in-link/mint.mjs ./src/lib/sign-in-link/mint.mjs

USER 1001:1001

EXPOSE 3000
ENV PORT=3000
ENV HOSTNAME="0.0.0.0"

ENTRYPOINT ["./docker-entrypoint.sh"]
