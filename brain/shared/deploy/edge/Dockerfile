# shared/deploy/edge/Dockerfile · brain-edge: Caddy 2.11.9 without the file capability on its binary, nothing else.
#   docker build -f shared/deploy/edge/Dockerfile -t brain-edge:<label> shared/deploy/edge
FROM caddy@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
RUN setcap -r /usr/bin/caddy
