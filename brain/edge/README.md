# Edge image

Caddy 2.11.9 with its standard modules, compiled here from its released source with Go and the libraries its `Dockerfile` names pinned to current versions. When a Caddy release carries these versions, the image goes back to the publisher's own. `main.go` is the publisher's own. The binary asks for no file capability: the chart runs it with no privileges, and a binary that asks for one would not start. It runs as the unprivileged user the chart sets (10001). Its configuration is mounted by the chart, not baked in.

`registry.sh` reads what Docker Hub holds for one tag; the workflow that publishes this image uses it before and after the push.
