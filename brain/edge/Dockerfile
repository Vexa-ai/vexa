# edge/Dockerfile · brain-edge: Caddy 2.11.9 without the file capability on its binary, on Alpine's current packages.
#   docker build -f edge/Dockerfile -t brain-edge:<label> edge
FROM caddy:2.11.9@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
# The base image is older than Alpine 3.24's current packages: bring them up to date, and stop the build if OpenSSL or
# BusyBox is still below the release that carries its security fixes (raise the floors when a scan names a newer one).
RUN apk upgrade --no-cache \
 && apk add --no-cache 'libcrypto3>=3.5.10-r0' 'libssl3>=3.5.10-r0' 'busybox>=1.37.0-r35' \
 && setcap -r /usr/bin/caddy
# The user the chart runs it as; ports are above 1024, so it needs no privilege.
USER 10001:10001
