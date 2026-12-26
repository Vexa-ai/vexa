# calendar_sync — ICS feed → planned meetings

One concern: turn a user's secret ICS calendar feed into PLANNED meeting rows (intent status
`scheduled`, complete `data.calendar_sources[].event` provenance) so the Meetings surface shows what's coming and the
auto-join sweep sends the bot when each meeting starts. No OAuth — the user pastes the
secret-address ICS URL Google Calendar / Outlook already provide (`PUT /user/calendar`, identity
domain).

## Public surface
- `parse_ics(text, now, horizon_days=14)` → `{"events": [PlannedEvent], "cancelled_uids": […]}`
  (pure). **One event per UID — the next upcoming occurrence only** (a recurring meeting reuses one
  link; two active rows on one native id would violate `uq_meeting_active_user_platform_native`).
  A series is expanded in the event's own timezone, so it keeps its wall-clock time across a clock
  change.
  Every event carries a JSON-safe snapshot of all VEVENT properties, parameters, nested components,
  top-level VCALENDAR properties, and the series master for an override. The joinable link is the first
  one found in `X-GOOGLE-CONFERENCE`, `LOCATION`, then `DESCRIPTION`. Link-less
  events still import honestly; only recognized links arm auto-join.
- `sync_user(store, user_id, parsed, auto_join_default, …)` → upserts through the SAME planned-meeting
  store primitives `POST /meetings` uses (advisory-locked). Intent rows follow the feed; FSM rows
  are never touched; a manual plan on the same link and at the same time (within five minutes), or
  with no time, is ADOPTED (uid stamped), not duplicated; one for another time keeps its time and
  takes its place among the events on that link: an armed event before it gets the link, and the plan gets it
  back when that event is over (`data.auto_join_waiting.link` remembers it);
  vanished/cancelled UIDs retire their still-planned rows. When two different events carry one link,
  the armed one that starts first holds it; the other keeps a link-less row and takes the link
  on the sweep after the holder is over. `data.auto_join_waiting` (`{code: "link_in_use", message}`)
  says so on that row. It is not a failure, and it names nothing of the other event: a row is read by
  people who may not see that one.
  Three rules the whole-row semantics rest on:
  `auto_join` is DERIVED from the connected calendars' policy **unless** the user pinned it on that
  row (`data.auto_join_user_set`, written by `PATCH /meetings/{id}`). A `scheduled_at` the user set there
  is kept, with the event's own time beside it (`data.calendar_scheduled_at`), until the event gets another
  time; an event that is over does not end a later time the user set. Rows imported before plural
  calendars — bare `data.calendar_uid`, no sources — are claimed only by the `legacy=True` connection,
  which is also the one that may retire them. A finished occurrence (the bot was there, or the user
  stopped it, had switched it off or deleted its plan) is not planned again, and takes over no other plan, whether of its
  own series or on its link: the series' plan for a later date stays where it is, and one left at the
  finished occurrence or before it is retired, unless the user switched its bot off or made it for that
  occurrence.
- `local_time_changeover()` → `(begins, ends)` or `None`: for a deployment that planned series by
  stepping them in UTC and moves to the event's own timezone (env `VEXA_CALENDAR_LOCAL_TIME_FROM` and
  `VEXA_CALENDAR_LOCAL_TIME_UNTIL`, parsed at boot). `parse_ics` takes it as `changeover`. All of it is in
  [`changeover.py`](./changeover.py): the earlier of a meeting's two times decides which of them it is
  planned at, never the clock, and a meeting that ended, or whose bot was switched off, at the other
  reading's time stays so.
  The operator's side:
  - a setting reaches every replica before the time it names, with a sync interval and the auto-join
    lead to spare (ten minutes at the defaults), and no replica that plans otherwise is left by then;
  - to go back, set the end to such a time. It may be before the beginning: every meeting is then
    stepped in UTC;
  - a time that has passed is not changed. The one exception moves over again after an end: once the
    end is two days past, no meeting is between its two times, and a new beginning with no end can be set;
  - once every meeting planned before the beginning is over (the horizon, 14 days), the beginning can
    go. A deployment that set an end keeps both until it has moved over again.
- `fetch_ics(url, client=None)` — **SSRF-pinned** (`vexa_shared.outbound_url.build_pinned_transport`), no redirects; pass a `build_ics_client()` to share one connection pool across a sweep.
  `build_ics_client` builds the transport with the operator's calendar-feed allowance
  (`feed_allowance()`, env `VEXA_CALENDAR_FEED_ALLOW`, parsed at boot): internal hosts/networks a
  feed may be served from. Nothing else in meeting-api uses it. See
  [Calendar sync → Enterprise settings](../../../../../shared/docs/docs/how-to/calendar-sync.mdx).
  The body streams: it is judged a feed or not on its first bytes and abandoned past
  `CALENDAR_MAX_ICS_BYTES` (default 10 MB) or `MAX_FETCH_S` (two minutes) in all.
- `fetch_configs(admin_api_url, secret)` — the internal discovery hop, page by page. `[]` means
  nobody has a feed; an answer short of every page raises `CalendarConfigsUnavailable`: the sweep
  skips the tick, and sync-now answers `503`, never the `404` of a person with no feed.

## Files

| File | What it holds |
|---|---|
| `sweep.py`, `runner.py` | everybody's calendars, on the clock; one person's whole pass |
| `sync_now.py`, `router.py` | one person's calendars, on request; the routes for it and for the last result |
| `connections.py`, `fetch.py` | who has a calendar connected; the feed's text |
| `ics.py`, `ics_snapshot.py`, `occurrences.py` | the feed as meetings to plan; an event as JSON; when it happens next |
| `sync.py`, `sources.py`, `past_runs.py` | the changes to the rows; which calendars a row came from; what earlier runs mean |
| `rule_walk.py` | walking a repeating event's rule, within a bound on steps and on time |
| `changeover.py`, `stamps.py` | moving to the event's own timezone; the last result in Redis |

## Wiring (entrypoint)
The `calendar-sync` loop (`boot/loops_outbound.py`) runs one sweep per `CALENDAR_SYNC_INTERVAL_S`
(default 300 s): configs → grouped by user → up to `CALENDAR_SYNC_CONCURRENCY` (`sweep.py`) users at a time,
each reading its meeting rows ONCE and threading them through that user's calendars over one shared
pinned client (per-user try/except — one bad feed never stalls the sweep) → WS frames per changed
row → `cal:sync:{user_id}` redis stamp (`last_sync`/`last_error`/counts, read back by the dashboard's
calendar popover). A config arrives in one of three shapes: live (feed URL), `deleted` (tombstone),
or `paused` (`enabled: false`) — the latter two parse as an empty feed, so a disconnected or paused
calendar leaves no meeting armed. Unset `ADMIN_API_URL`/`INTERNAL_API_SECRET` → the loop no-ops
(capability degrade, not boot-fail).

## Dependencies
`icalendar` + `python-dateutil` (both FINOS Category A), imported lazily. Depends on
`meeting/record` (meeting_link + the planned-meeting store port), `bots/lifecycle` (whether an occurrence may get another
bot), `doors` (the caller, and text that may be stored) and `vexa_shared.outbound_url`.
