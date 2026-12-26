# authority

Asks a separately deployed authority whether one bot session may be admitted, and at each one-minute
boundary after whether it may continue (`service-authority.v1`). It knows nothing of payment, prices, plans
or customers; with no authority configured every session is allowed.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `contract.py` | the contract's version and closed sets, each written once |
| `request.py` | `ServiceAuthorityRequest`: admit, probe, continuation |
| `decision.py` | `ServiceAuthorityDecision`: parsed, bound to its request, fresh; and the two decisions the service writes itself |
| `caller_words.py` | the message and link a refusal carries for the person refused |
| `billing_treatment.py` | the billing treatment an admission fixes, carried and never interpreted |
| `wire_time.py` | timestamps on the wire, always UTC |
| `sweep.py` | `run_service_authority_sweep`: decide the due minutes, then carry out the stops |
| `minute_boundaries.py` | each running session asked once per minute, each answer recorded |
| `debt.py` | minutes a bot ran through while the authority could not be reached, asked about later |
| `teardowns.py` | a decided stop carried out once, by one replica |
| `ports.py` | `ServiceAuthority`, `AuthoritySessions`, `Workloads` |
| `http_authority.py` | the authority over HTTP, with a signed request |
| `allow_all.py` | no authority configured |
| `config.py` | `ServiceAuthorityConfig`, and what makes an endpoint safe |
| `from_env.py` | `VEXA_SERVICE_AUTHORITY_CONFIG`, `VEXA_SERVICE_AUTHORITY_SECRET` |
| `fakes.py` | `RecordingAuthority`, a stand-in for the authority in tests |
| `errors.py` | denied, unavailable, unreachable, misconfigured |

## Unavailable authority

`failure_policy=closed` governs admission: `POST /bots` answers 503
`service_authority_unavailable`. For a bot already in its meeting,
`continuation_on_unavailable` decides. `"stop"` stops it at the first minute that cannot be decided.
In `observe` mode no deny is written: the minute is booked as debt, as for an unreachable authority, and asked
about again.

`"continue"` (the default) keeps the bot only while the authority is unreachable: no connection, a timeout or a
5xx (`ServiceAuthorityUnreachable`), or while it refuses the call itself with 401, 403, 404 or 429
(`ServiceAuthorityNoVerdict`, logged as an error with its status only): that is no decision on the customer. A
new bot is refused in both cases. An answer that cannot be trusted (malformed, stale, bound to another request,
or any other status that is not 2xx) stops it as before. A meeting whose requests
always end in a 5xx keeps its bot, its minutes unsettled, for as long as that lasts.

An authority that answers later than `timeout_ms`, or whose answer is lost, has decided the minute and stored
the decision. Asked again with the same `request_id`, it returns that decision with its first `decided_at`. A
decision on a minute is therefore in time from the start of that minute on, however late it arrives; one from
before its minute, or from the future, is stale. The tolerance is `response_max_age_seconds` (30 by default). An
admission or a probe is decided now: its answer is stale once it is older than that.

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
