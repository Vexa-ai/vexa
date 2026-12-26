# session_profile

A signed-in bot's browser session is a small set of files
([`session-profile.v1`](../../../../shared/contracts/session-profile.v1)). A bot reads them before it
launches and hands the rotated ones back at teardown. This folder is the only path by which they reach the
store, and it admits only the live bot of that profile.

A profile has one of two homes: a bot account (kept by the credential broker, through
[`bot_accounts`](../bot_accounts/README.md)), or the deployment's one signed-in profile (`BOT_AUTHENTICATED`:
an S3 prefix the bots can read and only this service can write).

## Files

| File | Why it exists |
|---|---|
| `router.py` | the contract's two routes and how each failure is answered |
| `write_back.py` | `PUT`: find the profile's home, check the bot is live, check the body, store |
| `restore.py` | `GET`: a bot that joins as a bot account reads that account's files |
| `live_bot.py` | what both flows ask: is this the newest session of its meeting, running or just ended |
| `bot_credential.py` | the MeetingToken, admitted for exactly the session in the path |
| `profile.py` | which paths and sizes a profile may have, read from the schema |
| `upload_body.py` | the profile on the wire: parse, size cap, encode |
| `errors.py` | how a body, a bot, an account or the store refuses |
| `ports.py` | `SessionRows`, `AccountProfiles`, `SessionWriter` |
| `storage_s3.py` | `SessionWriter` over S3 |

`session-profile.v1.schema.json` is a verbatim copy of the contract's sealed schema, the same file
[`@vexa/remote-browser`](../../../../bot/modules/remote-browser/src/session-profile.v1.schema.json) reads.
`gate:fact-parity` (`session-profile-contract`) fails when either copy differs from the contract. To change
it: edit the contract, re-seal, copy it over both.

## `PUT /internal/browser-session/{session_uid}`

The bot finds this address in its invocation (`sessionWritebackUrl`, set for a signed-in bot only). The
body is the contract's `WritebackBody`, the answer its `WritebackResult`.

| Check, in this order | Refusal |
|---|---|
| the bot's MeetingToken, for exactly this session | 401 |
| the meeting's bot account: not found signed out, and bot accounts configured | 409 |
| no bot account: `BOT_AUTHENTICATED` on, the store complete, the bots' key pair not a storage root pair | 409 off, 503 misconfigured |
| the newest session of this meeting (a bot account) or of the deployment's profile, its meeting running or ended at most 600 s ago | 403 |
| the body's size | 413 |
| every entry exactly a path and its data, every path in the profile and named once, sizes within the limits; one bad entry refuses the body | 422 |

A store failure is a 502 that names nothing secret. A refusal past the token is logged as
`session_writeback_refused` with its reason, a stored one as `session_writeback_stored`.

On a bot account the profile is stored only while the account is still at the sign-in this bot was started
from (`meeting.data.bot_account_verified_at`; credential-broker.v1 `if_verified_at`); otherwise 409. Bots of
one sign-in may all write back, and the last one wins.

## `GET /internal/browser-session/{session_uid}`

For a bot on a bot account (`sessionRestoreUrl` in its invocation): the account's files.

| Check, in this order | Refusal |
|---|---|
| the bot's MeetingToken, for exactly this session | 401 |
| bot accounts configured | 409 |
| the meeting was started on a bot account | 404 |
| the newest session of this meeting, still running, on that account | 403 |
| the broker answers | 502 |
