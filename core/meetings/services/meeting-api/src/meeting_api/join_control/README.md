# join_control — which join code, join_policy and bot each launch runs

Per launch, meeting-api chooses three things from ONE document the operator changes without a
deploy, the join rollout (`join-rollout.v1`, `<bucket>/join-bundles/rollout.json`, written by
`join-bundle rollout` in `core/meetings/modules/join`):

- **bundle**: a signed `@vexa/join` bundle (invocation.v1 `joinBundle`, with a presigned URL) or
  `baked`. The bot verifies sha256 + Ed25519 against keys baked into its image and falls back to its
  baked module on any failure, reporting which ran (`meetings.data.join_bundle`).
- **join_policy**: every joining retry and timeout (invocation.v1 `joinPolicy`), held to
  `contracts/invocation.v1/join-policy.bounds.json` before it is sent. It also carries meeting-api's own
  joining retries: `google_meet.respawn*` (`lifecycle/meet_respawn.py`) and `retry.*`
  (`lifecycle/retry.py`).
- **bot rule**: `{"order": ["own","company","guest"], "company_use": "all"|"admins"|"none"}`, which
  `bot_accounts.resolve_for_spawn` applies when the request leaves the bot to us.

A launch takes the first variant whose `match` admits it (`test_rooms`, `users`, `workspaces`,
`everyone`, filtered by `platforms`) and whose `percent` bucket (a stable hash of variant, person and
meeting) it falls in, else the default. The choice is written to `meetings.data.join_control`
(variant, why, rollout rev, bundle, policy and its hash, bot rule, which kind of bot joined).

**Off unless `VEXA_JOIN_CONTROL=on`.** A bot older than invocation.v1 `joinPolicy`/`joinBundle`
refuses them, so turn this on with the bot image that reads them. An unreadable rollout is the
built-in default (baked module, legacy env as the policy, env bot rule): logged, never a failed spawn.

Entry points: `choose()` (pure), `JoinControl` (store reader with a 30 s cache, presigner),
`default_control()` (the deployment's, or None when off). Tests: `tests/test_join_control.py`, and
`tests/test_bot_accounts.py` for the spawn path.
