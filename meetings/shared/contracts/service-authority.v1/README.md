# service-authority.v1

The generic, policy-free request/decision contract used by meeting-api before
admitting a bot and at each one-minute active-service boundary.

Action `probe` asks the admission question with no side effect on the deciding service: the same
fields as `admit`, no `admitted_at` or `boundary_at`, the same decision shape, and nothing admitted, recorded or
bootstrapped. meeting-api sends it before a bot-account sign-in or check browser.

The request carries only authoritative service facts. The decision carries a
reason and optional stop scope. The reason is opaque but for one declared value:
`concurrency_limit_reached` on a denied `admit` or `probe` means the request was
refused only because the account is at its concurrent bot cap, so the caller may
queue it and ask again (`golden/Decision.full.json`). meeting-api's admission
queue does so; every other reason is passed through and never branched on. Payment providers, customer records,
prices, balances, endpoint URLs, credentials, and hosted plan vocabulary are
deliberately absent.

Requests are serialized once and signed over
`<X-Webhook-Timestamp>.<exact-body-bytes>` with HMAC-SHA256. The response echoes
`request_id` and `service_identity`; the consumer rejects cross-bound or stale
responses. Contextual invariants apply across the two schema shapes: an
admission decision cannot carry `stop_scope`, while a denied continuation must
carry `stop_scope: "billable_service"`. A response that violates either rule is
unavailable, never an advisory denial that leaves paid work running.

An allowed decision may carry an optional `billing_treatment`
(`metered` · `included` · `commitment`): how the deciding service bills the
service it admits. The consumer never interprets it. It freezes the admission's
value in the meeting's admission record (a continuation never changes it), and
a named operator system target receives it as `data.meeting.billing_treatment`,
so a downstream ledger rates a meeting by its admission. A value the consumer does
not know is ignored (reported as absent), never a reason to refuse service. A
denied decision carries none.

An allowed admission may carry an optional `minutes_left`: how many whole minutes of this service the
account may still use, shared by all its running services. The consumer passes it to the caller that
started the service (`data.minutes_left` in the answer to `POST /bots`; not to a room
whose bot another account pays for, and in no webhook), keeps it nowhere and never acts
on it. It is absent when nothing limits the service; a malformed value is dropped, and a denied decision
carries none (`golden/Decision.allow-minutes.json`).

`service-authority.schema.json` is sealed by `meetings/shared/checks/seals/contracts.json`. Goldens are
the wire specification and are validated by `validate.mjs`.
