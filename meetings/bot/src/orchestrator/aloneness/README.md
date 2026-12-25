# orchestrator/aloneness

Decides from the remote audio, not from a participant count, that everyone else has left; and tells an empty room from
a bot that has stopped hearing.

| File | Why it exists |
|---|---|
| `index.ts` | The folder's one door. |
| `activity-tap.ts` | The record capture writes and the monitors read: last frame, last sound, streams, head count. |
| `roster.ts` | The page's head count: whether it shows nobody but the bot, and for how long. |
| `verdict.ts` | What a rule may answer, and the two basic rules: silence, and a sounding source. |
| `never-heard.ts` | The longer wait of a bot that has heard nobody yet, on Zoom, Teams and Jitsi. |
| `people-still-here.ts` | The longer silence while the page's head count names somebody besides the bot; off by default. |
| `deaf-capture-guard.ts` | The rule for connected streams that deliver nothing: a broken capture, not an empty room. |
| `monitor.ts` | Asks every rule on a timer; one repair of a deaf capture, then the leave. |
| `deaf-lane-monitor.ts` | Sound arrives and nothing is transcribed: said once, with where the audio went. |
| `silence-window.ts` | How long the silence must last. |
| `polling.ts` | How often the monitors look and repeat themselves. |

## How long the bot waits

| What the bot knows | It leaves |
|---|---|
| somebody was heard, then nobody | after the silence window (`BOT_ALONE_SILENCE_WINDOW_MS`, 10 minutes) |
| nobody was ever heard: no stream, or a stream proven quiet | on Zoom, Teams and Jitsi `BOT_NEVER_HEARD_WINDOW_MS` (15 minutes) after capture was first ready; elsewhere after the silence window |
| streams are connected and deliver no frame | one capture restart after the silence window, the leave one window later |
| the page's fresh count names somebody besides the bot, and nobody is heard | when `BOT_PEOPLE_STILL_HERE_WINDOW_MS` is set (off by default): that long after the last sound, or later where one of the first two rows says so; a capture that delivers nothing still ends as the third row says |

Which value wins: the caller's own `max_time_left_alone` or `everyone_left_timeout` (`everyoneLeftTimeout` in the
invocation) is the window for all of it, and `BOT_NEVER_HEARD_WINDOW_MS` is then not read. Without one, the never-heard
wait is `BOT_NEVER_HEARD_WINDOW_MS`, or the silence window where that is longer. A missing or bad value, or one outside
10 minutes to 4 hours, gives 15 minutes. The bot's longest time in a meeting (`BOT_MAX_ACTIVE_MS`) is not moved by
the never-heard wait: when it comes first, it ends the meeting. The caller's own window also turns `BOT_PEOPLE_STILL_HERE_WINDOW_MS`
off; that value is 0 (off) or from 10 minutes to 2 hours, anything else keeps it off.

Read `activity-tap.ts`, `verdict.ts`, then `monitor.ts`.
