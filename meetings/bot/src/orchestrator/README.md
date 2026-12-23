# orchestrator

One meeting, from "ask to join" to "left": a state machine that reports every step as lifecycle.v1 and
decides when the meeting is over. It knows no browser, no Redis and no HTTP. Everything it needs from outside
is a port in `ports.ts`, so the whole flow runs with stand-ins.

```
joining -> [awaiting_admission -> (needs_help) ->] active -> completed
any step before active may end in failed
```

| File | Why it exists |
|---|---|
| `ports.ts` | The ports: what the state machine needs from outside. |
| `orchestrator.ts` | The state machine. |
| `act-dispatch.ts` | Sends each command received in the meeting to the part that performs it. |
| `signals.ts` | SIGTERM, SIGINT and SIGHUP: leave the meeting first, exit second. |
| `aloneness/` | When the bot is alone in the meeting. |
| `call/` | A Vexa call in place of a meeting page. |

Read `ports.ts` first, then `orchestrator.ts`.
