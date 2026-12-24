# zoom-sdk-capture

**One idea:** audio frames from Zoom's native SDK become `capture.v1` audio chunks: 16 kHz, one stable channel per participant, each stamped with the time the SDK gave it.

It neither joins nor leaves a meeting and loads no native code: the host hands in a port that delivers frames. The only dependency is `@vexa/capture-codec`. Nothing here is shared with the Zoom web page capture (`zoom-capture`).

## Layout (the same in every capture module)

| Role | File | What it holds |
|---|---|---|
| door | `src/index.ts` | the names other packages may import |
| capture | `src/capture.ts` | the composition: port frames → channels → `capture.v1` sink |
| | `src/port.ts` | what the host must supply: the frames, events and calls of the SDK runtime |
| | `src/faults.ts` | every reason capture can stop, as one table |
| audio | `src/audio.ts` | 32 or 48 kHz signed 16-bit mono → 16 kHz float, without aliasing |

No `speakers.ts`, `naming.ts` or `chat/`: the SDK gives each frame its participant's id and name.

## Reading order
`capture.ts` → `port.ts` → `audio.ts` → `faults.ts`.

## Rules the code keeps
- Per-participant audio is the default; mixed audio goes out on channel 999. The two are never fed into one pipeline.
- A frame's time is the SDK's, never restamped on arrival. Within a run of frames, time advances by samples; a gap of more than 100 ms is kept as silence, never closed.
- The local participant's own audio is left out when the SDK marks it.
- No name is made up: a chunk carries a name only when the SDK gave one.
- `receiving_audio` is reported only after a real frame. No frame within `noAudioMs` is a fault, and so is a stall after the first.
- `stop()` ends capture and finalizes the sink. It does not leave the meeting.

## Tests (each folder's own `tests/`)

- `src/tests/capture.test.ts` (lifecycle, interleaving, teardown), `src/tests/audio.test.ts` (conversion, anti-aliasing)

## Verify

```bash
pnpm --filter @vexa/zoom-sdk-capture build
pnpm --filter @vexa/zoom-sdk-capture test
node scripts/check-isolation.js    # imports only what it declares
```
