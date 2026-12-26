# voice-note-e2e — a voice note, end to end

_meetings eval · on a Docker host · #1783._

`run.sh` starts a throwaway Valkey container, the branch's **meeting-api** (real app, real Redis
writer, the bot's own ACL user, an in-memory meeting store) and **gateway** (real app, a fresh Ed25519
identity key, the production `websockets` relay) as local processes, and a real transcription
service. `client.py` then does what Minutes does: `POST /bots {"platform":"voice_note"}` through the
gateway, streams a speech WAV as capture.v1 frames over `WS /voice-notes/{id}/stream` at real-time
pace, says Stop, waits for the bot (`LocalBotRuntime`: the branch's `src/index.ts` under `tsx`, one
process per note) to report its terminal state, and reads the transcript it wrote to
`transcription_segments`. It prints seconds sent, acknowledged and transcribed, the bot's terminal
line and the text.

The speech is synthetic (`speech.txt` through `espeak-ng`), so the expected words are known.

Prerequisites on the host: `uv`, Node 22 + `pnpm install --filter @vexa/bot...` and a build of the
bot's workspace dependencies in this checkout, `espeak-ng`, `ffmpeg`, Docker for Valkey.

`client.py` alone needs none of these: against any running Vexa it reads the transcript through the API, as
[Voice notes](../../../../../shared/docs/docs/how-to/voice-notes.mdx) shows.

## Through a phone's browser — `room.mjs`

`client.py` drives the socket itself, so it never exercises a microphone, the dashboard's relay or its page. `room.mjs`
does, against a running stack with the dashboard and a speech service: Playwright's Chromium with a phone's screen and a
fake microphone that plays a speech WAV signs in with a one-time link, chooses *Record a room* from the menu, starts, loses
the network for `OUTAGE_SEC`, looks at another page, pauses, resumes, stops, and opens the text from the list of meetings.
It fails unless text came while recording, the page said that it was not connected, every sentence is in the text, the ones
said without a network too, and nothing was missed.

```bash
# in the Playwright image (mcr.microsoft.com/playwright, same version as the `playwright` package),
# where TARGET is the dashboard and its NEXTAUTH_URL is http://localhost:<a free port of the script's own>
SIGNIN_LINK_FILE=link.txt WAV=speech.wav TARGET=127.0.0.1:13000 node room.mjs
SHOTS=dir ...                # screenshots of every step
```

`speech.wav` is `speech.txt` spoken slowly and quiet noise after it: a microphone never gives exact silence, and the page
takes exact silence for a microphone that was taken away. The sign-in link is a credential: it is read from the file and
never printed.
