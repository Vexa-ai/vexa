# extension/src — MV3 source (esbuild entry points)

One file per build entry, plus the shared modules they import. esbuild
(`../build.mjs`) bundles each `.ts` to `dist/<name>.js`; the `.html` files are
copied alongside.

- `background.ts` — service worker. Owns the ingest WebSocket; encodes PCM to
  capture.v1 (`encodeAudioFrame`) and meeting events (`encodeEvent`); relays the
  offscreen's recording.v1 chunks (`RECORDING_CHUNK`) verbatim over the SAME WS;
  releases every microphone and stream when a session ends, whatever ended it;
  orchestrates Start/Stop/Pause, auto-start, tab re-inject, telemetry, and the dev stamp-watch reload.
- `content.ts` — isolated-world bridge. Relays audio/hint messages inpage → background
  and Start/Stop commands background → inpage; triggers auto-start on a meeting URL; stops the page's
  capture when the extension is switched off or removed.
- `inpage.ts` — MAIN-world capture loop. On Google Meet, wires each participant's `<audio>` and
  the local mic into the gmeet captor; emits `postMessage('audio', { index, pcm, speakerName })`.
  On Zoom and Teams it emits active-speaker hints (`speaker_activity`), and the local mic only when
  it is switched on in the panel (`local-mic.ts`).
  A microphone granted after a stop is released at once, here and in `offscreen.ts`.
- `offscreen.ts` — offscreen mic capture (voice note) + mixed tab-audio capture
  (YouTube, Zoom, Teams). Also tees that captured tab stream into `@vexa/record-chunker` →
  recording.v1 chunks (`encodeRecordingChunk`) → `RECORDING_CHUNK` messages (the ACQUIRE
  adapter; the desktop's `RecordingSink` assembles the master — ADR-0005). The ch1000
  mic AudioWorklet loads from `chrome.runtime.getURL('vexa-pcm-worklet.js')` (a
  file of the extension), NOT a `blob:` URL — MV3's extension-page CSP forbids `blob:`
  in script/worker-src. `build.mjs` emits `dist/vexa-pcm-worklet.js` from
  `@vexa/gmeet-capture`'s `WORKLET_SRC` (the SSOT). Only the extension's own pages load it, so the manifest opens no file to web pages.
- `mic-permission.ts` — one-time getUserMedia grant page (offscreen docs can't prompt).
- `sidepanel.ts` — capture-control UI (Start/Pause/Stop, settings, status) and the live transcript,
  grouped by `@vexaai/transcript-rendering`.
- `meeting.ts` — tab URL → `{ platform, nativeMeetingId }` for Google Meet, Zoom, Teams and YouTube.
- `endpoints.ts` — the deployment presets and overrides → the ingest and gateway URLs.
- `capture-liveness.ts` — the capture status rules: capturing only once an audio frame was seen,
  `no-signal` when frames stop.
- `meeting.test.ts` / `endpoints.test.ts` / `capture-liveness.test.ts` / `local-mic.test.ts` — unit tests
  (`pnpm test`). `background-release.test.ts` / `page-release.test.ts` — what a session opened is released.
- `sidepanel.html` / `offscreen.html` / `mic-permission.html` — page shells for the above.
