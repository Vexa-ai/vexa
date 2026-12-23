# deploy/production/flows

The hosted service runs the flows engine of v0.12.27, not the newer one in `core/flows`. The two are not interchangeable: the newer engine has another database schema, more settings and more event types, and `core/agent`, `core/crm` and the charts here are written for it.

`make-image.sh` makes the released engine from its own commit, `f64a7653acdd845224f6d7de16b58c081ff7234c` (tag v0.12.27, part of this branch's history): it takes `core/flows` and `behavior` as they are in that commit, never from the working tree. `Dockerfile` is that commit's recipe with two differences. The packages are the versions the released image holds, installed from `uv.lock` with their hashes checked, because the original recipe takes the newest ones on the day it runs. The base is the `python:3.12-slim` digest the other images here use, not the older one the released image holds, whose Debian packages have critical and high advisories that are fixed since.

    deploy/production/flows/make-image.sh <image:tag>

When the hosted service moves to the engine in `core/flows`, delete this folder.
