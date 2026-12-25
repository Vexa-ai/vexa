# @vexa/recording

**One idea:** a meeting's recording leaves the bot in pieces, each uploaded the moment it exists, so a bot killed mid-meeting has already delivered everything but its last few seconds. The master file is assembled from the pieces by whoever receives them, never on the capture side.

Contract: [`recording.v1`](src/contracts/recording-v1.md) (`seq`, `is_final`, `format`, bytes). The bot sends it as HTTP multipart to Meeting API's `/internal/recordings/upload`; the desktop sends the same chunk over its capture WebSocket, encoded by [`@vexa/capture-codec`](../capture-codec/).

## Files

| File | What it holds |
|---|---|
| `src/index.ts` | the door: everything a host may import |
| `src/deliver/recording-service.ts` | `RecordingService`: upload one chunk or one HLS file |
| `src/deliver/retry.ts` | how long an upload is tried again before its bytes are given up |
| `src/deliver/multipart.ts` | one multipart body and one POST, used by every upload |
| `src/acquire/recording-capture.ts` | `RecordingCaptureService`: the bot's display and the meeting's sound as live HLS, through one ffmpeg |
| `src/acquire/video-encoder.ts` | the ffmpeg arguments per codec and accelerator |
| `src/recording-assembler.ts` | collect chunks by seq; build the master on the final chunk or on close |
| `src/recording-codec.ts` | `buildRecordingMaster`: WebM chunks joined, WAV chunks merged under one header |
| `src/wav.ts` | the 44-byte WAV header |
| `src/log.ts` | `log` and `logJSON`, replaced by the host through `setLoggers` |
| `src/contracts/` | the contract and its golden vectors, which Meeting API's Python is held to as well |

The sound alone is taken in the meeting page, by [`@vexa/record-chunker`](../record-chunker/).

## Reading order

`deliver/recording-service.ts` → `deliver/retry.ts` → `deliver/multipart.ts` (the bot's side: a chunk leaves). Then `recording-assembler.ts` → `recording-codec.ts` (the desktop's side: chunks become one file). Then `acquire/` (video).

Dependencies point one way: the codec knows `wav.ts`, the assembler knows the codec, and nothing imports the host. This is a CommonJS package, so relative imports have no extension.

## Tests

```bash
pnpm --filter @vexa/recording build && pnpm --filter @vexa/recording test
```

| Test (in `src/tests/`) | Proves |
|---|---|
| `golden.test.ts`, `golden-lifecycle.test.ts` | the shared vectors byte for byte; Meeting API runs the same ones |
| `assemble.smoke.test.ts`, `wav-chunks.test.ts` | WAV headers removed and rewritten, extra RIFF chunks skipped, formats that differ refused |
| `init-segment.test.ts` | a WebM master keeps its header when chunk 0 is lost |
| `chunk-retry.test.ts` | a chunk made while the receiver restarts still lands; a 4xx other than 408 and 429 is permanent; the time budget ends the retries |
| `uploads.test.ts` | what RecordingService posts, against the upload goldens Meeting API reads too |

ffmpeg, the X display and PulseAudio need a real bot; its arguments are tested in the bot's own `recording/tests`.
