# capture/page

Functions that run inside the meeting page. Playwright sends each one to the browser as text, so a function here
imports no value, closes over nothing and reaches the page only through `globalThis`. What it needs arrives as its one
argument; what it sends back goes through a `__vexa*` function that `../bridge.ts` exposed. The capture logic itself
(resolvers, watchers, the mix selector) is in the page's capture script, where it has tests; these functions start it
and connect it.

| File | Why it exists |
|---|---|
| `install.ts` | What goes into every page before the meeting loads. |
| `per-channel.ts` | Google Meet: one channel per participant, and the head count of the tiles. |
| `per-track.ts` | Zoom, Nextcloud Talk: one channel per WebRTC track. With leave-out words on Zoom also who is shown at every poll. |
| `mixed.ts` | Teams, Jitsi: one combined stream, and its restart. |
| `transport-sensor.ts` | The RTP contributing-source poll of the mixed lane. |
| `teams-signals.ts` | Teams: the speaking outline, the captions reader, the codec watch. |
| `jitsi-signals.ts` | Jitsi: the dominant speaker and the chat. |
| `teams-chat.ts` | Teams with stop words: opens the chat panel, says whether the chat can be read, and reads what was written after the bot was let in. |
| `zoom-chat.ts` | Zoom with stop words or leave-out words: opens the chat panel, says whether the chat can be read, and reads it. |
| `roster-watch.ts` | Zoom, Jitsi: who is in the room, every two seconds, for a deployment that keeps it. |
| `stop.ts` | Stops whatever was started. |

A test name ending in `.boundary.test.ts` drives a real Chromium.
