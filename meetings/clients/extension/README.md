# extension — in-tab capture driver (Chrome, Manifest V3)

_Governed by `shared/docs/docs/governance/architecture.mdx` (P1–P12). A client app, not a library — `"private": true`, so the exports gate skips it._

Transcribes the meeting tab you are already in: no bot, no waiting room. It captures audio in your own
tab, streams **capture.v1** over a WebSocket to an ingest (the Vexa desktop by default), and shows the
live transcript in its side panel.

## Platforms

| Platform | Capture | Speaker names |
|---|---|---|
| Google Meet | one channel per participant, plus your mic | bound to each channel in the page |
| Zoom (web client), Microsoft Teams (web) | the tab's mixed audio, plus your mic when you switch it on | active-speaker hints read from the page |
| YouTube | the tab's mixed audio | none |

On Zoom and Teams your microphone stays closed until you switch on **Capture my microphone** in the side-panel
settings, also when a session starts by itself.

When a session ends, by Stop, a lost connection, or leaving the meeting page, every microphone and the tab audio
are released. A meeting you stopped does not start again by itself in the same tab; press Start.

The side panel also records a voice note from the mic, with no tab involved.

## Capture → ingest chain

```
Google Meet tab            inpage.ts     per-participant audio → AudioWorklet → 16 kHz PCM
Zoom / Teams tab           inpage.ts     active-speaker hints, and your mic when switched on
        │ window.postMessage
        ▼
content script             content.ts    → background
offscreen document         offscreen.ts  tab audio (Zoom, Teams, YouTube) or the voice-note mic → 16 kHz PCM → background
        ▼
service worker             background.ts capture.v1 frames and events → WebSocket
        ▼
        the ingest: ws://localhost:9099/ingest
```

`src/endpoints.ts` holds the two deployment presets; the side-panel settings pick one or override
either URL:

| Preset | Ingest | Gateway (transcript) |
|---|---|---|
| `desktop` (default) | `ws://localhost:9099/ingest` | `http://localhost:8056` |
| `custom` | `ws://localhost:8092/ingest` | `http://localhost:8056` |

`custom` is labelled "Custom port" (settings saved as `cloud` by earlier versions read as it): a second fixed local port, for a capture server or tunnel you run there yourself.
The capture ingest is served by the desktop; no deployment serves port 8092, and neither preset reaches Vexa's hosted
service. For anything else, set the two URLs.

## Build

```bash
node build.mjs          # one-shot build → dist/
node build.mjs --watch  # rebuild on change (the loaded extension reloads itself via build-stamp.txt)
```

esbuild bundles the source of the capture packages it uses (`@vexa/gmeet-capture`,
`@vexa/mixed-capture-core`, `@vexa/zoom-capture`, `@vexa/teams-capture`, `@vexa/record-chunker`,
`@vexa/capture-codec`) and of `@vexaai/transcript-rendering`, through the `alias` map in `build.mjs`.
`tsconfig.json` carries the same paths, and `scripts/check-isolation.js` fails on an import that is
neither declared nor in that map.

## Load it in Chrome

1. `node build.mjs` to produce `dist/`.
2. Chrome → `chrome://extensions` → enable **Developer mode** → **Load unpacked** → pick `dist/`.
3. Start the Vexa desktop so something is listening on the ingest URL.
4. Open the side panel (click the Vexa toolbar icon on the meeting tab), set your **API key** in
   settings and press **Start**. For Zoom, Teams and YouTube the toolbar click on that tab is what
   grants access to its audio; repeat it after the tab reloads.
