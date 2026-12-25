# orchestrator

One meeting, from "ask to join" to "left": a state machine that reports every step as lifecycle.v1 and
decides when the meeting is over. It knows no browser, no Redis and no HTTP. Everything it needs from outside
is a port in `ports.ts`, so the whole flow runs with stand-ins.

```
joining -> [awaiting_admission <-> needs_help ->] active -> completed
needs_help may also come straight from joining
any step may end in failed
```

| File | Why it exists |
|---|---|
| `index.ts` | The folder's one door for the entry point. |
| `ports.ts` | The ports: what the state machine needs from outside. |
| `run.ts` | What one run is given, how it may be bounded, and what it ends in. |
| `orchestrator.ts` | The state machine: the phases in order, and the two ways to end it from outside. |
| `lifecycle-reporter.ts` | Every status report: legal, in order, stamped once, with no meeting address in its text. |
| `reachability-gate.ts` | Refuses to join when the bot could never report about the meeting. |
| `join-phase.ts` | Ask to join, wait, and report why the bot was not let in. |
| `join-failure.ts` | What a failed join says about itself. |
| `active-phase.ts` | Start the engine and wait for the one thing that ends the meeting. |
| `teardown.ts` | Leave in order, every step bounded. |
| `bounded.ts` | Wait for a step on the way out no longer than its bound. |
| `active-cap.ts` | The longest a bot may stay, and the process deadline behind it. |
| `acts-tee.ts` | One subscription to the commands, several listeners. |
| `act-dispatch.ts` | Sends each command received in the meeting to the part that performs it, and answers the ones the bot cannot do. |
| `chat-consent.ts` | Posts a notice in the chat on admission and leaves on a stop word, when the caller asked for them. A line from before the bot was let in does not count; one whose time is up to 5 s older does, as clocks differ. |
| `retained-context.ts` | Who was seen in the meeting and when they spoke, for the last lifecycle event. |
| `signals.ts` | SIGTERM, SIGINT and SIGHUP: leave the meeting first, exit second. |
| `aloneness/` | When the bot is alone in the meeting. |
| `call/` | A Vexa call in place of a meeting page. |

Read `ports.ts` first, then `orchestrator.ts`, then the phase you need.
