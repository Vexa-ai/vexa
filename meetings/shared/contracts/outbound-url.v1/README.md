# outbound-url.v1 — may a server fetch a URL somebody else supplied

> **SEALED** — `outbound-url.schema.json` is pinned in `meetings/shared/checks/seals/contracts.json`; a change rides the
> human contract review (`pnpm seal:contracts` re-pins the hash).

Several images fetch URLs a person or a model supplied: customer webhooks and calendar feeds
(meeting-api), the transcription endpoint check (identity), custom-service calls and OAuth exchanges (the
credential broker), and the bot's transcription client. Each must refuse a URL that reaches this
deployment or its cloud: one rule, written here.

**The rule** (`ssrf.py` states it in full):
1. every address is checked as what it reaches — an IPv6 form that carries an IPv4 address
   (mapped, compatible, translated, 6to4, Teredo, NAT64, ISATAP) and a numeric host the resolver
   reads as IPv4 are read for that IPv4 address;
2. the refused ranges are explicit lists, not `ipaddress` flags;
3. the connection is pinned to the address that was checked, on every request and redirect;

and a host name that can only name this deployment (`localhost`, `*.localhost`, a cloud metadata
name, a single label) is refused before any lookup.

| File | What it is |
|---|---|
| `ssrf.py` | the canonical implementation (Python, stdlib only). The meetings images use `vexa_shared.outbound_url`, the same rule in modules. The credential broker, an image of its own, keeps the parts it uses in `outside/address.py`, held to the case table by its tests. |
| `outbound-url.schema.json` | the shape of the case table (sealed). |
| `golden/outbound-url-vectors.json` | the case table: addresses, host names and URLs, each with its verdict. Read by the suites of every implementation: meeting-api `vexa_meeting_api/events/webhooks/tests/test_outbound_url_vectors.py` and `@vexa/transcribe-whisper` `src/tests/url-guard.test.ts` from a byte-identical copy (fact `outbound-url-vectors`), the credential broker `broker/tests/test_ssrf.py` from the table itself. |
| `validate.mjs` | `gate:schema`: the golden and every copy a suite reads conform. |

**Changing the rule:** edit `ssrf.py` and the table here, copy the table over every site its parity
fact lists, make the same change in `url-guard.ts` and the broker's `outside/address.py`, and keep the three suites green. The seal covers the table's shape; the cases and
the code are held by the parity facts and the suites (ADR-0044).

## How it works

1. **A person saves a URL.** Where a URL is stored before it is used, the store checks it as
   written, with no lookup (`validate_url(..., resolve=False)`): scheme `http`/`https`, a host,
   no literal internal address, no deployment-only name. A refusal is a 422 the person sees.
2. **A server fetches it.** The fetching service resolves the host and checks every address it
   resolves to (`validate_url` returns a `PinnedURL`).
3. **The connection is pinned.** The pinned transports (`build_pinned_transport`,
   `build_pinned_sync_transport`) re-resolve and re-check at connect time and dial the checked
   address with the original `Host` header and TLS SNI, on every request and redirect. The
   TypeScript twin does the same through Node's `lookup` hook (`guardedLookup`).

Where each service applies it:

| Service (copy) | URL checked | Where |
|---|---|---|
| meeting-api (`vexa_shared.outbound_url`) | customer webhook, at send; calendar feed fetch | `events/webhooks/sink.py`, `events/webhooks/http_transport.py` (the pinned transport), `schedule/calendar_sync/adapters.py` |
| identity (`vexa_shared.outbound_url`) | the saved address for each participant's live sound (`PUT /user/participant-audio`), as written | `person/participant_audio.py` |
| identity (`vexa_shared.outbound_url`) | saved webhook (`PUT /user/webhook`), saved transcription endpoint (`PUT /user/transcription`), saved calendar feed | `person/webhook_doors.py`, `person/transcription_doors.py`, `person/calendars.py` |
| credential broker (`outside/address.py`) | custom-service calls and OAuth exchanges: the host must resolve only to public addresses | `calls/declared_call.py`, `calls/feed.py`, `calls/public.py`, `connect/own_app.py`, `connect/own_key.py` |
| bot (`@vexa/transcribe-whisper` `url-guard.ts`) | the person's own transcription endpoint, on every request (`publicOnly` when the endpoint's owner is the customer) | `transcription-client.ts` |
| meeting-api (`vexa_shared.outbound_url`) | a bot's `meeting_url`: the host must be the platform's (or, for Jitsi and Zoom front doors, the organisation's own) and resolve only to public or operator-listed addresses | `bots/spawn/meeting_host.py` |
| bot (`url-guard.ts`) | every navigation and redirect of the bot's browser: resolved and checked before Chromium follows it; any request to an internal literal or deployment-only name refused; an organisation's own meeting host pinned in Chromium's resolver | `meetings/bot/src/join/navigation.ts` |
| bot (`url-guard.ts`) | the receiver of each participant's live sound: resolved and checked before every connection, and again by the lookup the socket uses; redirects are not followed | `meetings/bot/src/participant-audio/sender.ts` |

The deployment's own endpoints, such as its bundled transcription service, are operator configuration and are not held to this rule.

**The one operator exception: `OperatorAllowance`.** An operator may name internal hosts and
networks that ONE kind of fetch may reach: calendar feeds served inside a corporate network
(`VEXA_CALENDAR_FEED_ALLOW`, read by meeting-api's ICS fetch and identity's save check) and meeting servers inside it
(`VEXA_MEETING_HOST_ALLOW`, read by meeting-api's spawn check and handed to the bot as invocation.v1
`meetingHostAllow`, where `url-guard.ts` `parseAllowance` applies the same rule).
`parse_allowance` builds it from deployment configuration and refuses a wildcard, a URL, a malformed
name, `localhost` and metadata names, and any network overlapping loopback, link-local (cloud
metadata), unspecified, multicast or reserved addresses. The check never admits those addresses even
when an entry seems to cover them. A listed host name may resolve to private addresses; other hosts
are admitted only to public addresses or addresses inside a listed network. The caller passes it
explicitly (`allow=`) to `validate_url`, `revalidate_at_connect` and the pinned transports; every
caller that passes nothing (webhooks, the broker) is unchanged, and the pin and
connect-time re-check apply to allowed fetches exactly as to others.

**Ownership.** The rule has one canonical copy, `ssrf.py` here, and one table,
`golden/outbound-url-vectors.json`. No service writes or
changes the rule at runtime. Paths above are relative to each service's source root.

## Why it complies

| Rule | How this contract meets it | Gate |
|---|---|---|
| P4: a cross-process contract is sealed | The case table's shape is sealed in `meetings/shared/checks/seals/contracts.json` | `gate:schema`, `gate:contract-version` |
| P8: the goldens are the spec | Every implementation's suite is held to every row of the one table | `gate:python`, `gate:node` |
| P2 and ADR-0044: images do not import each other | The meetings images take it from their shared library; the bot and the broker have their own, held to the table by their tests | `gate:isolation-py` |
| P23 and ADR-0044: no duplicated fact drifts | Every copy of the table is byte-compared with the golden, and the shared library is compared with `ssrf.py` | `gate:fact-parity` (fact `outbound-url-vectors`) for the table, `gate:config-contract` for the library |
| P18: fail loud | A refusal is a typed `SSRFError` (`SsrfError` in TypeScript) with a message the person sees; the bot's refusal is a non-retryable transcription fault | ungated: reviewed |

**Security.** Any caller may supply a URL; no caller may make a service reach loopback, private,
shared, link-local, metadata, documentation, reserved or multicast addresses, in any IPv4 or IPv6
notation, or a name that resolves to one. A record changed between check and connect is
re-checked at connect.

Deny tests:

| Where | Test file | Tests |
|---|---|---|
| meeting-api | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_ssrf.py` | `test_blocked_urls`, `test_dns_rebinding_to_private_blocked`, `test_sink_blocks_ssrf_without_touching_transport`, `test_every_form_of_an_internal_address_is_refused`, `test_a_name_resolving_to_any_form_of_an_internal_address_is_refused`, `test_a_connect_time_rebind_to_a_transition_form_never_dials` |
| meeting-api, the case table | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_outbound_url_vectors.py` | `test_address`, `test_hostname`, `test_url` |
| identity | `meetings/identity/vexa_identity/person/tests/test_saved_url_guard.py` | `test_an_internal_feed_is_refused`, `test_a_saved_url_is_checked_without_a_lookup` |
| meeting-api, the operator allowance | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/tests/test_internal_feed_allow.py` | `test_everything_else_stays_refused_with_an_allowance`, `test_a_listed_host_that_rebinds_to_metadata_at_connect_is_never_dialled`, `test_the_allowance_never_reaches_customer_webhooks`, `test_an_unsafe_or_malformed_entry_refuses_the_boot` |
| identity, the operator allowance | `meetings/identity/vexa_identity/person/tests/test_calendar_enterprise.py` | `test_with_an_allowance_everything_else_internal_is_still_refused`, `test_an_unsafe_allowance_entry_is_refused` |
| bot | `meetings/bot/modules/whisper/src/tests/url-guard.test.ts` | checks `address <addr>`, `url <url>` (every table row), `lookup refuses when any answer is internal`, `customer endpoint refused: …`, `the internal server was never reached` |
