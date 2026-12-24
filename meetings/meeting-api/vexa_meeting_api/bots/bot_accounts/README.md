# bot_accounts

A bot account is a saved signed-in browser profile, owned by one person or by the whole deployment
("company"), kept encrypted in the credential broker (credential-broker.v1, role `bots`) and never on this service's disk. A person signs one in
through a browser they watch live; a meeting bot then joins as it.

## Files

What a person does:

| File | Why it exists |
|---|---|
| `list_accounts.py` | list my accounts and the company's |
| `sign_in_session.py` | open a browser to sign an account in |
| `session_watch.py` | read the session's status as its workload moves; close it |
| `view_ticket.py` | a one-use ticket that admits one socket to the screen without a key |
| `live_view.py` | the screen itself: the client's files and the stream, relayed to the owner |
| `save_profile.py` | the signed-in profile becomes a saved account |
| `verify.py` | check that a saved account is still signed in |
| `default_account.py` | choose the account bots join as by default |
| `delete_account.py` | delete an account |

What the deletion of a person's account does:

| File | Why it exists |
|---|---|
| `forget_person.py` | the person's saved sign-ins and defaults go from the store |

What a meeting bot does:

| File | Why it exists |
|---|---|
| `join_as.py` | which account a new bot joins as, or none (a guest) |
| `write_back.py` | the bot takes the profile at launch and hands the rotated one back |
| `signed_out.py` | a bot found the account signed out: mark it, tell the meeting the remedy |

What they share:

| File | Why it exists |
|---|---|
| `accounts.py` | `BotAccounts`: the ports plus one method per flow above |
| `router.py` | the routes, as a table |
| `browser_admission.py` | may this person start a browser now: spend gate, one at a time, cost bounds |
| `browser_workload.py` | start and stop the browser workload |
| `account_lookup.py` | read one account, with one 404 for unknown and not-yours |
| `company_policy.py` | who may use and who may manage a company account |
| `session_records.py` | a session and a check as records: statuses, lifetimes, tokens |
| `platforms.py` | the platforms, ids, and the key a meeting carries for its account |
| `settings.py` | every environment reading, once |
| `reap.py` | close expired sessions and checks |
| `feature.py` | the `browser_bots` switch |
| `errors.py` | `BotAccountRefused` and the broker's faults |
| `ports.py` | `BrokerClient`, `SessionStore`, `AdminOracle`, `VncUpstream`, and `Ports` |
| `broker_http.py`, `redis_sessions.py`, `admin_http.py`, `vnc_http.py` | the production side of each port |
| `broker_assertion.py` | the signed header each broker call carries. A verbatim copy of `meetings/shared/contracts/credential-broker.v1/assertion.py`, held to it by a check: never edit it here |
| `fakes.py` | the stand-in side of each port; the default of an app that keeps no accounts |

## Routes

| Route | Flow |
|---|---|
| `GET /bot-accounts` | `list_accounts.list_for` |
| `POST /bot-accounts/sessions` | `sign_in_session.open_session` |
| `GET /bot-accounts/sessions/{session_id}` | `session_watch.owned_session` |
| `DELETE /bot-accounts/sessions/{session_id}` | `session_watch.close_session` |
| `POST /bot-accounts/sessions/{session_id}/ticket` | `view_ticket.ticket_for` |
| `GET /bot-accounts/sessions/{session_id}/view/{path}` | `live_view.view_file` |
| `WS /bot-accounts/sessions/{session_id}/vnc` | `live_view.relay_screen` |
| `POST /bot-accounts/{account_id}/verify` | `verify.verify` |
| `PUT /bot-accounts/{account_id}/default` | `default_account.set_default` |
| `DELETE /bot-accounts/{account_id}` | `delete_account.delete_account` |
| `PUT /internal/bot-accounts/sessions/{session_id}/profile` | `save_profile.save_profile` |
| `GET /internal/browser-session-check/{check_id}` | `verify.check_profile` |
| `POST /internal/bot-accounts/checks/{check_id}` | `verify.check_result` |

`GET /internal/browser-session/{session_uid}`, the meeting bot's restore, is served by
`session_profile` beside the write-back: both are routes of session-profile.v1.

Only the person who opened a session may read, view or close it; anybody else gets 404 (the socket
closes 4404), the same answer as a session that does not exist. The internal routes take the
workload's own token, random and stored only as its SHA-256.

## Configuration

| Key | |
|---|---|
| `VEXA_BOT_ACCOUNTS_BROKER_URL` + `VEXA_BOT_ACCOUNTS_KEY_FILE` | capability `bot_accounts`. Either unset: every route answers **409** `bot accounts are not configured on this deployment`, and `POST /bots` spawns guest bots as before. A key file that does not exist yet counts as unset; one that is unusable refuses the boot |
| `VEXA_FEATURES` | the install's switched-on features. Empty (the release default) leaves `browser_bots` **off**: the public routes refuse `feature_disabled` and the MCP lists no bot-account tool. `all` or a list naming `browser_bots` serves them; `all,-browser_bots` takes it back. Saved accounts stay in the broker either way |
| `VEXA_COMPANY_BOT_USE` | who may **use** a company account: `all` · `admins` (default; the instance admins and the admin account) · `admin_account` · `none`. The company's statement of this rule is `_global/POLICIES.md` `company_bot_use`; this env carries it to meeting-api until meeting-api reads policies itself. Managing a company account (sign in, sign in again, check, delete) is for the admin account, and for instance admins unless `VEXA_BROWSER_BOTS_WHO` is `admin_account` |
| `VEXA_BOT_ACCOUNT_MAX_MEETINGS` (10, 1..100) | live meetings one bot account (own or company) serves at once. The default pick takes a random usable company account under it; every account full is a guest bot (`bot_account_pool_full`). An explicit account id at its limit is a 409. A soft cap: concurrent spawns can overshoot by the spawns in flight |
| `VEXA_BOT_ACCOUNTS_SESSION_TIMEOUT_S` (900) · `VEXA_BOT_ACCOUNTS_CHECK_TIMEOUT_S` (180) | how long a session / check runs before the reaper (`BOT_ACCOUNTS_REAPER_INTERVAL_S`, 30) closes it and stops its workload; the workload's `maxLifetimeSec` is the backstop |
| `VEXA_BROWSER_BOTS_WHO` (`all`) | who may open a sign-in or check browser: `all` · `admins` · `admin_account` |
| `VEXA_BOT_SIGNIN_EXTRA_HOSTS` | exact host names of a company identity provider the sign-in browser may also reach |
| `VEXA_BOT_ACCOUNTS_MAX_BROWSERS` (0) · `VEXA_BOT_ACCOUNTS_OPENS_PER_HOUR` (0) | browsers open at once on the deployment, and opens per person per hour; 0 is no bound |
| `VEXA_BOT_ACCOUNTS_MAX_PER_OWNER` (3) · `VEXA_BOT_ACCOUNTS_MAX_COMPANY` (20) | saved accounts per platform for one person, and for the company |
| `VEXA_BOT_ACCOUNTS_WORKLOAD_HOST` (`vexa-{workload_id}`) | the workload's name on the bots network (runtime.v1 `WorkloadStatus` carries no address) |

Roles come from admin-api `GET /internal/users/{id}/is-admin` (`ADMIN_API_URL` + `INTERNAL_API_SECRET`:
`is_admin`, `admin_account`), cached 30 s; any failure is neither role.

## The meeting bot

`POST /bots` `bot_account` (an id, `default` or `none`) is resolved by `join_as.py`. When the lifecycle
records `auth_session_missing` on such a meeting, `signed_out.py` sets the account `signed_out` and the
meeting's data gets `bot_account: {id, state: "signed_out", remedy: "browser_session_open"}`.
