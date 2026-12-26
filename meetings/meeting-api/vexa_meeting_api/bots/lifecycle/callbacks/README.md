# lifecycle/callbacks

The two doors a meeting's status arrives on (the bot's and the runtime's), and the one entry both drive. A status
change does the same things whoever reported it.

| File | What it does |
|---|---|
| `router.py` | `mount_lifecycle`: the three routes, and what they share on `app.state` |
| `admit.py` | who may post to each door: the bot by its session's token, the runtime by its signature |
| `bot_events.py` | the bot's door: the next Google Meet pod in place of an end, and a bot that reports after its end |
| `runtime_events.py` | the runtime's door: a workload that never started or is gone ends its meeting |
| `hot_launch.py` | tells a starting bot what to run |
| `apply.py` | the shared entry: check, restore, advance, persist, close, announce |
| `meeting_row.py` | the one call that writes a bot's record to its meeting row |
| `meeting_end.py` | what is settled once, when a meeting ends |
| `announce.py` | who is told of a move |
| `ports.py` | what the doors need from outside, and `CallbackParts`, the bundle it travels in |
| `alone.py` | `create_app`: the bot's door with the record in memory and nothing behind it |

```
POST /bots/internal/callback/lifecycle -> admit -> bot_events ------+
POST /runtime/callback                 -> admit -> runtime_events --+-> apply_lifecycle_event
sweeps, in process (app.state.apply_lifecycle_event) ---------------+

apply_lifecycle_event: schema (422) -> newest bot only -> restore the record -> advance (409)
    -> persist, only over an earlier status -> close the meeting (at its end) -> announce
```

The check and the advance refuse an event. So does the meeting row: with several replicas, a report that comes late
finds the row further on than the record of the replica it reached. That replica then takes the row's state and asks
again, which makes the report a repeat (200) or an illegal move (409). Every other failure is logged, so a bot's
callback never fails on a side effect.

The steps after a meeting's end write only while the row still has that end: the owner may have continued the
meeting meanwhile, and the row is then the next run's.

The order matters in four places:

- The bot's `meeting.status_change` envelope is made before the meeting is closed, so it holds the record as the event left it.
- The transcript is flushed first when a meeting ends. A delete that waited for the end runs last, because every
  step before it writes the row it read.
- An operator's send runs beside the customer's webhook. The bot's answer waits for it, except on `meeting.started`.
- Nothing is sent twice for a repeated event.

Bots of release 0.14 can be in calls while the services are upgraded. Their tokens and bodies are accepted as long
as `MEETING_TOKEN_SECRET` holds the value `ADMIN_TOKEN` had, and a runtime of 0.14 is as long as
`RUNTIME_CALLBACK_SECRET` holds what `RUNTIME_API_TOKEN` had (`tests/test_bots_of_0_14.py`).
