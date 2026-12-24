# edge/Dockerfile · brain-edge: Caddy 2.11.9 with its standard modules, compiled here, on Alpine.
#   docker build -f edge/Dockerfile -t brain-edge:<label> edge
# Compiled from its released source with Go and the libraries named below pinned to current versions. When a Caddy release
# carries these versions, this file goes back to the publisher's image with the file capability taken off its binary.
FROM golang:1.27.5-alpine3.25@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS caddy
ENV CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-trimpath
WORKDIR /caddy
# The publisher's own main.go: Caddy's standard modules, no plugin. As a dependency, Caddy keeps its version in the binary, so
# `caddy version` and an image scan can read it.
COPY main.go ./
# Go checks every module against sum.golang.org; the two hashes below also hold Caddy and golang.org/x/net to their bytes. The
# list compared after them says that Go took exactly the versions asked for.
RUN go mod init brain-edge \
 && go get github.com/caddyserver/caddy/v2@v2.11.9 golang.org/x/net@v0.64.0 github.com/klauspost/compress@v1.20.2 \
      go.opentelemetry.io/otel@v1.47.0 go.opentelemetry.io/otel/trace@v1.47.0 go.opentelemetry.io/otel/sdk@v1.47.0 go.opentelemetry.io/otel/sdk/log@v1.47.0 \
 && go mod tidy \
 && grep -qxF 'github.com/caddyserver/caddy/v2 v2.11.9 h1:bhZtcRKQOq0fuLvEgCdPYvUxXyGn9kzjG4lh2332DTE=' go.sum \
 && grep -qxF 'golang.org/x/net v0.64.0 h1:53ifrhEzp+ONK30skBCpjs0ucZyn/eIpWUhqQQjrFNM=' go.sum \
 && [ "$(go list -m golang.org/x/net github.com/caddyserver/caddy/v2 github.com/klauspost/compress \
      go.opentelemetry.io/otel go.opentelemetry.io/otel/trace go.opentelemetry.io/otel/sdk go.opentelemetry.io/otel/sdk/log | sed 's/.* //' | tr '\n' ' ')" \
      = 'v0.64.0 v2.11.9 v1.20.2 v1.47.0 v1.47.0 v1.47.0 v1.47.0 ' ] \
 && go build -mod=readonly -tags nobadger,nomysql,nopgx -ldflags '-s -w' -o /usr/bin/caddy . \
 && caddy version | grep -qF v2.11.9

FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
# The base image is older than Alpine 3.22's current packages: bring them up to date, and stop the build if OpenSSL or
# BusyBox is still below the release that carries its security fixes (raise the floors when a scan names a newer one).
RUN apk upgrade --no-cache \
 && apk add --no-cache 'libcrypto3>=3.5.10-r0' 'libssl3>=3.5.10-r0' 'busybox>=1.37.0-r24' ca-certificates mailcap \
 && mkdir -p /config/caddy /data/caddy /etc/caddy /srv && chmod 1777 /config/caddy /data/caddy
# No file capability on the binary: the chart runs it with no privileges, and a binary that asks for one would not start.
COPY --from=caddy /usr/bin/caddy /usr/bin/caddy
ENV XDG_CONFIG_HOME=/config XDG_DATA_HOME=/data
WORKDIR /srv
EXPOSE 80 443
# The user the chart runs it as; the chart's ports are above 1024, so it needs no privilege.
USER 10001:10001
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
