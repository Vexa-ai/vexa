# capture

Everything that crosses between the meeting page and the bot's Node process after the bot is in the
meeting. Audio, speaker evidence and chat come in; speech and chat lines go out.

The page side runs the capture script (`window.VexaBrowserUtils`), which this folder loads but does not
contain. Values cross as plain data through functions named `__vexa*`.

| File | Why it exists |
|---|---|
| `index.ts` | The folder's one door for the entry point. |
| `bridge.ts` | Exposes the functions the page calls, starts the page capture of the platform's lane, returns its stop. |
| `capture-loader.ts` | Which capture script this launch injects: the signed bundle its hot configuration names, or the file in the image. |
| `frame-intake.ts` | Frames from the page into the gate ([`refusal/`](../refusal/README.md)), and what passes it into the tape and the lane. |
| `frame-taps.ts` | Per frame: a copy for telemetry, and a loudness reading for "is anyone still here". |
| `speaker-hints.ts` | "Who is lit" from the page, on the audio's clock. |
| `transport-edges.ts` | RTP contributing-source edges: where a turn starts and ends. |
| `observations.ts` | Typed observations stored beside the captured signal. |
| `teams-captions.ts` | A Teams caption is stored; its author is naming evidence. |
| `teams-caption-enable.ts` | Switches Teams captions on, only when a setting asks. |
| `browser-launch.ts` | Launches the browser the bot joins through, and closes it. |
| `meeting-frame.ts` | The frame a meeting really runs in. |
| `page-in-use.ts` | The page the bot is seated on, for a Teams meeting in which it may change once. |
| `teams-hearing.ts` | The one line per Teams meeting that says whether the bot could hear, and why it left. |
| `recording-tap.ts` | Recording chunks from the page to the recording sink. |
| `speak.ts` | The bot speaks: the microphone button and the player. |
| `chat-send.ts` | The bot writes a chat line, confirmed once it shows. |
| `gmeet-embedded-chat.ts` | Reads and writes Google Meet's chat when it is an embedded Google Chat. |
| `chat-reading.ts` | Whether the bot reads the meeting's chat right now, so a stop word written there is heard. |
| `page/` | What runs inside the meeting page. |

Read `bridge.ts` first, then the `page/` file of one platform, then the sink its signals reach.
Tests of what runs inside the page are in `page/tests/`; those that need a real Chromium are named `*.boundary.test.ts`.
