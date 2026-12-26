# Hot debug container for the isolated joining layer — runs the brick FROM SOURCE
# in a reproducible environment (Linux + Xvfb + humanized X11 + noVNC). Edit src/
# on the host, re-run, see it live at http://localhost:6080/vnc.html — no rebuild.
#
#   make debug URL="https://meet.google.com/xxx-xxxx-xxx"        # local egress
#   make debug-cloud URL="..." CLOUD_HOST=<host>                 # other egress IP
#   make debug-rate URLS=urls.txt COUNT=10 GAP=30                # find the IP throttle threshold
#
IMAGE := meet-join-debug
ENV_IMAGE := vexa/meet-join-env:dev
SRC_MOUNT := -v $(CURDIR)/src:/pkg/src -v $(CURDIR)/debug:/pkg/debug
CLOUD_HOST ?=
COUNT ?= 10
GAP ?= 30
BRANCH ?= $(shell git rev-parse --abbrev-ref HEAD)

.PHONY: env debug image debug-cloud debug-rate check

# The brick's runtime-shape SOURCE OF TRUTH (Playwright + humanized X11 stack).
# Both this debug image and the vexa-bot service build FROM it.
env:
	docker build -f Dockerfile.env -t $(ENV_IMAGE) .

# Build the debug image (inherits env). Builds env first if missing.
image: 
	@docker image inspect $(ENV_IMAGE) >/dev/null 2>&1 || $(MAKE) env
	docker build -f debug/Dockerfile -t $(IMAGE) .

# Hot watch: build image if missing, then run with LIVE host source mounted.
# Source is executed via tsx — a host edit + `make debug` again is instant.
debug:
	@docker image inspect $(IMAGE) >/dev/null 2>&1 || $(MAKE) image
	@echo ""
	@echo "  Watch live →  http://localhost:6080/vnc.html"
	@echo ""
	docker run --rm -it -p 127.0.0.1:6080:6080 $(SRC_MOUNT) -e MEETING_URL="$(URL)" $(IMAGE)

# Same container, DIFFERENT network position — the egress IP is the only variable
# (#444: Google's gate keys on IP reputation). CLOUD_HOST is any ssh-able box:
#   a residential machine → a second household vantage (different ASN; NOT datacenter)
#   a throwaway cloud VM  → a datacenter network position
# Source is rsync'd live so the cloud run is hot too (no commit needed).
debug-cloud:
	@test -n "$(CLOUD_HOST)" || { echo "set CLOUD_HOST=<ssh host>"; exit 2; }
	ssh $(CLOUD_HOST) 'mkdir -p /tmp/meet-join-debug'
	rsync -az --delete --exclude node_modules --exclude dist ./ $(CLOUD_HOST):/tmp/meet-join-debug/
	ssh $(CLOUD_HOST) 'cd /tmp/meet-join-debug && docker build -f debug/Dockerfile -t $(IMAGE) . >/dev/null'
	@echo ""
	@echo "  Watch live (tunneled) →  http://localhost:6080/vnc.html"
	@echo ""
	ssh -t -L 6080:localhost:6080 $(CLOUD_HOST) 'cd /tmp/meet-join-debug && docker run --rm -p 127.0.0.1:6080:6080 -v /tmp/meet-join-debug/src:/pkg/src -v /tmp/meet-join-debug/debug:/pkg/debug -e MEETING_URL="$(URL)" $(IMAGE)'

# Rate-limit probe — repeated joins at a controlled cadence from THIS egress,
# logging outcomes, to find where the platform throttles the IP. Fresh URLs in
# URLS=<file> (one meet url per line). For a datacenter IP, ssh to CLOUD_HOST and
# run there. Reliable auto block-detect = #444; until then also watch noVNC.
debug-rate:
	@docker image inspect $(IMAGE) >/dev/null 2>&1 || $(MAKE) image
	URLS="$(URLS)" COUNT="$(COUNT)" GAP="$(GAP)" bash debug/rate.sh

check:
	node scripts/check-isolation.js
