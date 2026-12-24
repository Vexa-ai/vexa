# adapters

The bot's connections to the world outside the browser: Redis, HTTP and LiveKit, each behind a port of the
orchestrator (`../orchestrator/ports.ts`). `../wiring/` builds them.

| File | Why it exists |
|---|---|
| `lifecycle-http.ts` | Status reports: posted to meeting-api with the session's token, in order. One from inside the meeting is tried until meeting-api takes or refuses it; the end, a bounded number of times. |
| `transcript-redis.ts` | The transcript: a stream entry for the durable copy and a publish for the live view. Each entry is signed for its meeting, and the collector drops any other. |
| `acts-redis.ts` | Commands from the user: subscribes to the meeting's channel and passes on those the contract knows. |
| `voice-note-redis.ts` | The audio of a voice note, read from its stream. |
| `livekit-room.ts` | The room of a call that has no meeting page. |
| `livekit-guarded.ts` | The way to a user's own LiveKit server: checked addresses only, no redirects. |
| `livekit-signal-filter.ts` | Takes the addresses such a server may not name out of its messages. |
| `redis-client.ts` | The one way to open a long-lived Redis connection. |
| `redis-lazy-connect.ts` | Connects on first use, once, however many callers ask at the same time. |
| `redis-session-end.ts` | When a Redis client stops reconnecting: a finished bot's Redis user no longer exists. |

The tests stand in for the client or for `fetch`, so they need no Redis and no network.
