# shared/deploy/pooler/Dockerfile · brain-pooler: PgBouncer from Alpine's own package, nothing else.
# Built and pushed into the deployment's registry like every other image; production never pulls a third-party pooler image.
#   docker build -f shared/deploy/pooler/Dockerfile -t brain-pooler:<label> shared/deploy/pooler
# The config is not baked in: the chart mounts pgbouncer.ini (ConfigMap) and the auth file (Secret) at /etc/pgbouncer.
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
RUN apk add --no-cache pgbouncer=1.24.0-r0 && pgbouncer --version
USER 10001:10001
EXPOSE 6432
ENTRYPOINT ["/usr/bin/pgbouncer"]
CMD ["/etc/pgbouncer/pgbouncer.ini"]
