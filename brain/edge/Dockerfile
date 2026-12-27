# edge/Dockerfile · brain-edge: Caddy 2.11.9 with its standard modules, compiled here, on Alpine.
#   docker build -f edge/Dockerfile -t brain-edge:<label> edge
# Compiled from its released source with Go, golang.org/x/net and klauspost/compress pinned to current versions, and with our
# configuration in it: one digest names both the program and its rules. When a Caddy release carries
# these versions, this file goes back to the publisher's image with the file capability taken off its binary.
FROM golang:1.27.5-alpine3.25@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS caddy
ENV CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-trimpath
WORKDIR /caddy
# The publisher's own main.go: Caddy's standard modules, no plugin. As a dependency, Caddy keeps its version in the binary, so
# `caddy version` and an image scan can read it.
COPY main.go ./
# Go checks every module against sum.golang.org; the hashes below also hold the versions chosen here to their bytes.
RUN go mod init brain-edge \
 && go get github.com/caddyserver/caddy/v2@v2.11.9 golang.org/x/net@v0.64.0 github.com/klauspost/compress@v1.20.2 \
 && go mod tidy \
 && grep -qxF 'github.com/caddyserver/caddy/v2 v2.11.9 h1:bhZtcRKQOq0fuLvEgCdPYvUxXyGn9kzjG4lh2332DTE=' go.sum \
 && grep -qxF 'golang.org/x/net v0.64.0 h1:53ifrhEzp+ONK30skBCpjs0ucZyn/eIpWUhqQQjrFNM=' go.sum \
 && grep -qxF 'github.com/klauspost/compress v1.20.2 h1:v5tiZvm1KGLyg5d5oXdXe3lsSPrbEUiKoXGia//I7Qo=' go.sum \
 && [ "$(go list -m golang.org/x/net github.com/klauspost/compress github.com/caddyserver/caddy/v2 | tr '\n' ' ')" = 'golang.org/x/net v0.64.0 github.com/klauspost/compress v1.20.2 github.com/caddyserver/caddy/v2 v2.11.9 ' ] \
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
COPY Caddyfile /etc/caddy/Caddyfile
COPY hosts/*.caddy /etc/caddy/hosts/
# The eight forms three of the switches give, and the addresses of pages, are checked here, so an image with a wrong rule is never made.
RUN export EDGE_HOST=brain.example.test EDGE_CORE=core:8080 EDGE_BROKER=broker:8100 XDG_DATA_HOME=/tmp/check XDG_CONFIG_HOME=/tmp/check; \
    for confirm in on off; do for published in on off; do for connections in on off; do \
      EDGE_CONFIRM=$confirm EDGE_PUBLISHED=$published EDGE_CONNECTIONS=$connections \
        caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile || exit 1; \
    done; done; done; \
    EDGE_PAGES=on EDGE_PAGES_HOST=pages.example.net EDGE_CERTIFICATES=local caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile || exit 1; \
    rm -rf /tmp/check
# Certificates are state: the deployment mounts a volume at /data. Nothing else is written.
ENV XDG_DATA_HOME=/data XDG_CONFIG_HOME=/tmp/config
WORKDIR /srv
EXPOSE 8080 8443
# The user the chart runs it as; both ports are above 1024, so it needs no privilege.
USER 10001:10001
# --watch: a deployment may lay the same files over /etc/caddy; a change there is taken without a restart, and open requests go on.
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile", "--watch"]
