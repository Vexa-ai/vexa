# spawn/auto_join

A planned meeting with a time means the bot comes. One tick finds the planned meetings whose time has
arrived and sends each its bot through the same `request_bot` that `POST /bots` runs, unless a block list
says the calendar's bot must never join it.

| File | Why it exists |
|---|---|
| `sweep.py` | one tick (`auto_join_tick`): which planned meetings are due, the refusals in order, the start |
| `block_list.py` | domains and addresses a calendar's bot never joins: how the list is read and matched |

A failed start is written on the meeting row (`data.auto_join_error`, `data.auto_join_next_retry`) and
logged. `data.auto_join_last_attempt` is written before each start, so one calendar occurrence gets at most
one bot per retry interval, however many rows it has.

Settings: `AUTO_JOIN_LEAD_S`, `AUTO_JOIN_GRACE_S`, `AUTO_JOIN_RETRY_BACKOFF_S`, `AUTO_JOIN_ALLOW_UNCAPPED`,
`VEXA_AUTO_JOIN_BLOCK`. The service's start reads them and hands them to the tick.

```
.venv/bin/python -m pytest vexa_meeting_api/bots/spawn/auto_join    # from meetings/meeting-api
```
