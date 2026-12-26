# wiring

Where each port of the orchestrator gets its real implementation. `src/index.ts` calls these in order; nothing else
imports this folder. A file here builds things and connects them. It makes no decision about a meeting.

| File | Why it exists |
|---|---|
| `control-plane.ts` | The channels to the control plane: lifecycle.v1 and transcript.v1 out, acts.v1 in, and the reachability probe. |
| `hot-stamp.ts` | Puts what this launch actually ran (`bot_hot`) on every lifecycle event, and sends `active` once more when audio first flows. |
| `telemetry.ts` | The optional recording of the captured signal, the bot's own log and the final transcript; the log lines a failed meeting reports. |
| `meeting-health.ts` | What watches a running meeting, and the faults reported on its last event. |
| `room-line.ts` | One log line a minute, numbers only: people on the page, marks of speech, sound that came. |
| `language.ts` | The live transcription language and the command that changes it. |
| `session.ts` | What every kind of session is given and what it hands to the orchestrator. |
| `session-kind.ts` | The choice between the kinds of session. |
| `browser-meeting.ts` | A meeting joined through a browser page. |
| `teams-seat.ts` | The bot’s seat in a Teams call, and its move to a second page. |
| `hot-choice.ts` | Which join module and capture script a browser meeting runs: signed ones, or the image's own. |
| `meeting-chat.ts` | The meeting's chat: lines into the transcript, the consent notice, the line that asks the bot to leave. |
| `no-browser.ts` | The stand-ins used when the browser cannot start, so the meeting still ends in a clean `failed`. |
| `backend-meeting.ts` | A meeting taken by a backend: an official source, or a worker entry's own. |
| `source-ending.ts` | How a source's own end (the meeting is over, the permission was withdrawn) ends the bot's meeting. |
| `meeting-backend.ts` | Connects such a backend (`../sources/port.ts`) to the lane, and the controllers of a session without a page. |
| `mix-clock.ts` | Keeps a mix whole in time: what a source left out becomes silence, since the mixed lane counts samples. |
| `voice-note.ts` | A voice note: audio arrives on a redis stream; no page, no admission. |
| `call.ts` | A call: the bot listens hidden in a LiveKit room. |
| `teardown.ts` | Closing everything in order after the meeting, each step best-effort. |
