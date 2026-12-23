# live

Needs a started container. The Python files are piped into it by `make -C meetings/shared/deploy/lite test`,
and `bot_displays.py` and `bot_browsers.py` by `concurrent-bots.sh`.

- `service_checks.py` — piped into the booted container by `make -C meetings/shared/deploy/lite test`: the
  services' admin key is none of the published values, and admin-api reads its delegation store as
  it admits a worker token: the function `/internal/validate` awaits (found in `delegation_tokens.py`), run
  with admin-api's environment, admits a probe token only while its live record exists and no
  revocation does. `test_service_checks.py` (offline) fails if that function is renamed.

- `program_environments.py`, `child_identities.py` — run by `make -C meetings/shared/deploy/lite test` inside the
  booted container: the runtime caller credential has its three holders only; a worker for a numeric
  and a named subject and a bot started through the runtime run as non-root uids of their own with
  no_new_privs, a dispatch with an unmappable subject starts nothing, and as each child identity no
  other process's environment, root's state or a secret on a command line is readable.

- `concurrent-bots.sh` — the release smoke test and the **sole issuer** of the
  `release/vm-validated` commit status: ≥2 concurrent bots must reach `joining`
  on per-bot profile dirs with zero Chromium SingletonLock signatures (the #478
  failure class fires at browser launch, so no meeting admission is needed), and,
  through `bot_displays.py` run inside while they are up, each on its own X display
  that no other bot can open or capture, and through `bot_browsers.py`, each browser
  sandboxed and holding none of the bot's environment, with user namespaces refused to
  every process but the runtime and the bots.
  Runs in CI as a `release-images / validate-lite` step against the published image, and
  on any clean host after `IMAGE_TAG=vX.Y.Z make lite`; post the attestation with
  `POST_STATUS=1 GIT_SHA=<released sha>` (sole issuer of `release/vm-validated`).

- `model-catalog-boot.sh` — agent-api starts from the image with the model catalog unset and set, and loads the
  contracts it reads. Belongs to agent-api, and goes with it.
