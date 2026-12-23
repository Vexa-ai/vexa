# offline

What the image's files say, read as text or run piece by piece. No container. From `../../`: `uv run pytest`.
`support.py` reads the start as one script: `entrypoint.sh` with the steps of `boot/` in the order they run.

- `test_storage_where.py` — `make storage-where`, using temporary
  env files and subprocesses; no Docker required.

- `test_storage_credentials.py` — `storage-credentials.sh` mints the storage root pair into
  `.env` and replaces a published one, the entrypoint refuses storage on an unset or published pair,
  and one refused list holds across the script, the Makefile, the entrypoint and compose.

- `test_child_isolation.py` — what the image gives non-root children (read-only browser
  install, root-only Valkey data and store, the tools user, each bot's own screenshot directory,
  PulseAudio socket and X display — its cookie, and the check that its display's sockets are its own
  Xvfb's — no VNC, Valkey's password off its command line, root's runtime directory and the admin
  key file root-only).

- `test_admin_token.py` — Lite's admin key is never a published value. `make up` replaces an
  unset or published `ADMIN_TOKEN` in `.env` with a minted key, the entrypoint refuses a published
  one, and the refused list is the one admin-api, meeting-api and flows use.

- `test_meeting_keys.py` — the keys that sign bots' tokens, derive their Redis passwords and sign
  the runtime's events take the admin and runtime keys of an install that has them, a value of their own
  on a new one, and may be equal.

- `test_database_password.py`, `test_dispatch_signing_key.py`, `test_dashboard_secret.py` — no
  published database password, dispatch signing key or dashboard secret; each is minted (and the last
  two kept across restarts) or refused.

- `test_env_file_hygiene.py`, `test_image_by_path_reads.py`, `test_runtime_environment.py`,
  `test_workspace_store.py` — `.env.example` is a valid `--env-file`; the image ships every
  file its services read by path; what each program's environment holds; agent-api's workspace dir
  and the runtime's mount target are one path.

- `test_shared_library.py` — the image holds one copy of the meetings services' shared library, and
  each of them finds it after its own source.

- `test_image_supply.py` — the runtime image and Lite's runtime venv install nothing
  outside `uv.lock` (the ASGI server is a locked `production` group), uv is a release past the fixed
  advisories, and Lite takes it as a checksum-verified binary rather than a piped script.
