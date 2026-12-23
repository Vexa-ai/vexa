# boot

The steps of the start, one file per subject. `../entrypoint.sh` calls them in order; in the image they lie
in `/app/lite/boot`.

- `environment.sh` — What each program is given, root's directories, and the supervisor's config
- `secrets.sh` — Each secret is taken from the operator, minted, or refused
- `database.sh` — Where the database and Redis are
- `storage.sh` — Where recordings go, the key pair for it, and agent-api's session store

A step either leaves the environment ready for the next one or stops the container with its reason. A key
exported here reaches every program in the container; one that only some may hold is not exported but
rendered into their part of the supervisor's config (`../bin/render-supervisord`).
