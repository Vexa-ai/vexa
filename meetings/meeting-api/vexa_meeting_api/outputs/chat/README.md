# chat

In-meeting chat: a person hands the bot a line to type into the meeting, learns whether it
appeared, and reads the meeting's chat back. Chat lines are stored as transcript segments, so
this folder holds no store of its own beyond the short-lived record of each send.

## Files

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `router.py` | `POST /bots/{platform}/{native_meeting_id}/chat`, `GET .../chat/{request_id}`, and the HTTP status of each failure |
| `send.py` | `ChatSend.send`: one send as its ordered steps |
| `rate_limit.py` | `ChatRateLimit`: how many posts a meeting takes per window |
| `delivery.py` | `ChatDeliveryLedger`: queued, then posted or failed as the bot reports |
| `segments.py` | chat cut out of a transcript and shaped for api.v1 and ws.v1 |
| `ports.py` | `ChatRows` |
| `errors.py` | one class per refusal |

The read of the lines, `GET /bots/{platform}/{native_meeting_id}/chat`, is served with the transcripts
(`transcripts/app.py`) from `segments.py`. The routes are imported from `router.py`, not from the door: the
transcripts import the door, and the routes need the bot's command channel.

Redis: `chat:send:{request_id}`, `chat:rate:meeting:{meeting_id}:{window}`, channel `va:meeting:{id}:chat`.
