# orchestrator/aloneness

Decides from the remote audio, not from a participant count, that everyone else has left; and tells an empty room from
a bot that has stopped hearing.

| File | Why it exists |
|---|---|
| `index.ts` | The folder's one door. |
| `activity-tap.ts` | The record capture writes and the monitors read: last frame, last sound, streams, head count. |
| `roster.ts` | The page's head count: whether it shows nobody but the bot, and for how long. |
| `verdict.ts` | What a rule may answer, and the two basic rules: silence, and a sounding source. |
| `deaf-capture-guard.ts` | The rule for connected streams that deliver nothing: a broken capture, not an empty room. |
| `monitor.ts` | Asks every rule on a timer; one repair of a deaf capture, then the leave. |
| `deaf-lane-monitor.ts` | Sound arrives and nothing is transcribed: said once, with where the audio went. |
| `silence-window.ts` | How long the silence must last. |
| `polling.ts` | How often the monitors look and repeat themselves. |

Read `activity-tap.ts`, `verdict.ts`, then `monitor.ts`.
