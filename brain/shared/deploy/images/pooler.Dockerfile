# Of what is the image of the pooler made? PgBouncer from Alpine's own package, nothing else.
# Built and pushed into the deployment's registry like every other image; production never pulls a third-party pooler image.
#   docker build -t brain-pooler:<label> - < shared/deploy/images/pooler.Dockerfile      it takes no file of ours
# The config is not baked in: the chart mounts pgbouncer.ini (ConfigMap) and the auth file (Secret) at /etc/pgbouncer.
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
# The base image is older than Alpine 3.22's current packages: bring them up to date, and stop the build if OpenSSL or
# BusyBox is still below the release that carries its security fixes (raise the floors when a scan names a newer one).
RUN apk upgrade --no-cache \
 && apk add --no-cache 'libcrypto3>=3.5.10-r0' 'libssl3>=3.5.10-r0' 'busybox>=1.37.0-r24' pgbouncer=1.24.0-r0 \
 && pgbouncer --version
USER 10001:10001
EXPOSE 6432
ENTRYPOINT ["/usr/bin/pgbouncer"]
CMD ["/etc/pgbouncer/pgbouncer.ini"]
