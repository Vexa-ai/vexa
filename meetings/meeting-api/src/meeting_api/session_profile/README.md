# meeting_api/session_profile — an authenticated bot's session write-back

_meeting-api · module · the only path by which a bot's rotated browser session reaches the store._

In authenticated-bot mode (`BOT_AUTHENTICATED=true`) every bot restores the deployment's stored
browser session from `BOT_USERDATA_S3_PATH` with the `BOT_S3_*` key pair, which is **read-only**
(Compose's storage-init grants it Get + List on that prefix and nothing else). On clean teardown the
bot hands its rotated session back here, and this module stores it with meeting-api's own storage
credentials (`S3_*`, else `MINIO_*`) at `BOT_S3_ENDPOINT` / `BOT_S3_BUCKET`.

## Route

`PUT /internal/browser-session/{session_uid}` — the [`session-profile.v1`](../../../../shared/contracts/session-profile.v1)
contract's route (`x-routes`, read from it as `SESSION_WRITEBACK_ROUTE`); `include_in_schema=False`;
bots only, the gateway routes nothing here. Body: the contract's `WritebackBody`,
`{"files": [{"path": "<profile path>", "data": "<base64>"}]}`; answer: its `WritebackResult`.
The bot finds the route at the URL the spawn puts in its invocation (invocation.v1
`sessionWritebackUrl`, built by `bot_spawn` for authenticated spawns only, this session's uid in the
path); it derives none.

| Check | Refusal |
|---|---|
| `Authorization: Bearer <MeetingToken>` admitted for exactly `session_uid` (`meeting_token.admit_session`) | 401 |
| `BOT_AUTHENTICATED` on, store complete, bots' pair not a storage root key or secret (`bot_spawn.auth_session_config`) | 409 off · 503 misconfigured |
| the session is the newest one of the token's meeting (a bot account: `MeetingRepo.get_meeting_by_session`; the `BOT_AUTHENTICATED` profile: the newest spawned on the identity, `MeetingRepo.latest_auth_session`), and the meeting is live or ended < `WRITEBACK_GRACE_S` (600 s) ago | 403 |
| body ≤ `MAX_BODY_BYTES` | 413 |
| every entry exactly `{path, data}`; every path a SESSION_PROFILE path named once (no traversal, absolute, backslash or control characters); each file ≤ `maxFileBytes`; all ≤ `maxFiles` / `maxTotalBytes` — one bad entry refuses the whole body | 422 |

A store failure is a 502 naming nothing secret. Every refusal past the token is a `logevent.v1`
`session_writeback_refused` line with the reason; a stored write-back is `session_writeback_stored`.

## A bot account's write-back

A meeting spawned with a bot account (`meeting.data.bot_account_id`, [`bot_accounts`](../bot_accounts/README.md))
writes back to **that account in the credential broker**, not to the userdata store: step 2 is then
"bot accounts are configured" (409 otherwise) instead of `BOT_AUTHENTICATED`, step 3 matches the newest
session spawned on `bot-account:<id>`, and the body rules are the same. A bot whose meeting ended
`auth_session_missing` (the account found signed out) is refused (409): its profile is not written over
the account. So is a bot spawned from an older sign-in (409): the spawn records the account's
`verified_at` as `meeting.data.bot_account_verified_at`, and the broker stores the write-back only while
the account is `ok` and still at that `verified_at` (credential-broker.v1 `if_verified_at`), keeping it, so
bots from one sign-in keep rotating and none from before an admin's new sign-in overwrites it. A bot with
no recorded sign-in (spawned before this rule) is refused too. The matching restore (`GET /internal/browser-session/{session_uid}`, the contract's
second route) lives in `bot_accounts/router.py`.

## The profile

The profile is the `session-profile.v1` contract's `$defs.SessionProfile`, read from
[`session-profile.v1.schema.json`](session-profile.v1.schema.json): a **verbatim copy** of the
contract's sealed schema, the same file
[`@vexa/remote-browser`](../../../../bot/modules/remote-browser/src/session-profile.v1.schema.json)
restores and collects with. `gate:fact-parity` (`session-profile-contract`) fails when either copy
differs from the contract. To change it: edit the contract, re-seal, copy it over both.
[`tests/test_session_profile.py`](../../../tests/test_session_profile.py) runs the contract's
`PathVectors` (which remote-browser's matcher answers too), parses every `WritebackBody` golden and
refuses every `Refused` one.

## Files

- [`profile.py`](profile.py) — the vendored contract: `SESSION_PROFILE`, `SESSION_WRITEBACK_ROUTE`,
  `profile_path_refusal`, `parse_profile_upload`.
- [`router.py`](router.py) — the route and its four checks.
- [`writer.py`](writer.py) — `S3SessionWriter` (boto3, lazy) and the `SessionWriter` port.
