# service_authority

The meeting-api-owned, policy-free seam for asking an independently deployed
authority whether one bot session may be admitted or continue through a
one-minute service boundary.

Public surface: `meeting_api.service_authority`.

The module may depend on Python's standard library, `httpx`, the published
`service-authority.v1` wire contract, and injected meeting/runtime ports. It
must not know about payment providers, prices, balances, customer records, or
hosted plan policy. With no authority configured it uses the explicit
allow-all adapter, preserving the OSS self-hosted behavior.

## Unavailable authority

`failure_policy=closed` governs admission: `POST /bots` answers 503
`service_authority_unavailable`. For a bot already in its meeting,
`continuation_on_unavailable` decides. `"stop"` (the default) stops it at the
first minute that cannot be decided.

`"continue"` keeps the bot only while the authority is unreachable: no connection, a timeout or a
5xx (`ServiceAuthorityUnreachable`). An answer that cannot be trusted (malformed, stale, bound to
another request, or any other status that is not 2xx) stops it as before. A meeting whose requests
always end in a 5xx keeps its bot, its minutes unsettled, for as long as that lasts.

While it is unreachable, in `enforce` and `observe` mode, no decision is recorded,
`last_boundary_at` stays put, the minute is booked in `data.service_authority.debt_boundaries` (`record_service_authority_debt`),
`service_authority_fail_open meeting_id=… boundary=… reason=unavailable` is
logged once per minute, and the bot keeps running. A meeting left
without an answer is not asked about again that tick; after three in a row
(`UNREACHABLE_IN_A_ROW`) no other is either. The order changes every tick, so
meetings that never get an answer hold up no other for good.
Recovery replays each debt minute in order with the same `request_id` and the
stored `active_concurrency`; each decision settles its entry once
(`debt_settled_count`, `debt_open`). An enforced deny still stops the bot.
Debt outlives the session: every sweep also lists rows in any status whose
`data @> {"service_authority": {"debt_open": true}}`
(`list_service_authority_debt_sessions`) and replays their remaining debt
minutes, because the bot did run through them. A row stopped by a deny this
tick is replayed from the next tick, once its teardown is confirmed (a pending
stop is never overwritten by a later allow); such a row books no new minute,
and a deny on one of its minutes is recorded with
`teardown_skipped=meeting_not_live` and stops nothing. So each debt minute is
settled exactly once, provided the authority eventually answers it.
