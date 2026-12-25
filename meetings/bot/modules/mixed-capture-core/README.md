# @vexa/mixed-capture-core

**One idea:** for a meeting client that plays everyone through one mixed stream, turn that stream into 16 kHz PCM with an honest clock, and expose what the WebRTC transport says about it. No names from the mix: who is speaking comes from the platform's own capture module (`zoom-capture`, `teams-capture`, `jitsi-capture`); where each participant plays a track of their own, `tile-track-namer.ts` names it.

Page code: no Node, no Playwright, no imports from outside the package.

## Files

| Role | File | What it holds |
|---|---|---|
| door | `src/index.ts` | the names other packages may import |
| audio | `src/audio.ts` | a mixed stream → 16 kHz PCM, and its re-play to the speakers |
| | `src/capture-clock.ts` | the UTC time of each buffer's first sample |
| | `src/mix-watch.ts` | is the capture running, waiting or standing still, from the audio context's clock and the last buffer |
| | `src/quiet-receiver.ts` | proof that a silent frame is real silence and not a stalled source |
| | `src/remote-audio-hook.ts` | every remote audio track mirrored into a hidden audio element; the registry of peer connections |
| speakers | `src/csrc-poll.ts` | which transport sources are audible in the mix (edges only) |
| | `src/tile-track-namer.ts` | a name for a track, where a tile on the page plays each participant's own track |
| platform | `src/teams/index.ts` | the Teams folder's door |
| | `src/teams/main-audio.ts` | which Teams streams to capture: the server mix, or everything |
| | `src/teams/codec-guard.ts` | keep a Teams call on a codec the browser decodes |
| | `src/teams/codec-watch.ts` | say which codec arrived and whether it is being decoded |

No `capture.ts` and no `chat/`: the host composes the stream, and a mix has no chat.

The extension's offscreen document and the bot both use it.

## Reading order
`audio.ts` → `capture-clock.ts` → `mix-watch.ts` → `remote-audio-hook.ts` → `quiet-receiver.ts` → `csrc-poll.ts` → `tile-track-namer.ts` → `teams/main-audio.ts` → `teams/codec-guard.ts` → `teams/codec-watch.ts`.

## Dependencies point inward
`remote-audio-hook.ts` and `capture-clock.ts` import nothing. `quiet-receiver.ts`, `csrc-poll.ts` and `teams/codec-watch.ts` read the hook's registry. `teams/codec-watch.ts` reads the guard's counters; the guard knows nothing of the watch.

## Teams and its codecs

Teams can move a call to codecs of its own, which its page decodes itself: the browser's track then carries packets and no samples, and the capture records silence. `teams/codec-guard.ts` wraps `fetch` at document start and switches off each enabled `audioWasmCodec` block in Teams' calling config (`/config/v<N>/`). Every other request is untouched, and when the rewrite fails Teams gets the original answer. `teams/codec-watch.ts` only observes: it logs the codec that arrived with a verdict (`decoding`, `proprietary-codec`, `no-samples`, `no-inbound-audio`).

`teams/` is Teams vocabulary inside the common core. It is here because the bot's page bundle installs the guard before the remote-audio hook, from this package.

## Verify

```bash
pnpm --filter @vexa/mixed-capture-core build
pnpm --filter @vexa/mixed-capture-core test
```

The tests stub the browser's audio and WebRTC classes and lie in the `tests/` of the folder they test. The live path shows only in a real meeting.
