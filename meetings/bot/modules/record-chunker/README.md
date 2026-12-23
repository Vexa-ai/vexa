# @vexa/record-chunker

**One idea:** inside the meeting page, a MediaRecorder turns the meeting's audio into numbered base64 chunks and hands each to the host, ending with one chunk marked final. It runs in the browser, imports nothing, and assembles no file: the master is built from the chunks by whoever receives them.

Contract: the `recording.v1` chunk, `{ base64, chunkSeq, isFinal, mimeType }`, with `part` after a restart and `stopped` on a final chunk sent while nothing was being recorded.

## Files

```
src/
  index.ts             the front door: createRecordingTap, MediaRecorderChunker and their types
  types.ts             the chunk, the tap, and what a host passes to it
  tap.ts               createRecordingTap: record a given stream, or the whole page
  page-recording.ts    the recording of a page: wait for its audio, mix it, record it, restart what breaks
  mixer.ts             one stream that follows participants as they come and go
  chunker.ts           the recorder loop over a ready stream
  init-segment.ts      keeps the WebM header and re-attaches it if chunk 0 was lost
  playback.ts          is the page still playing its audio, and can it be made to play again
  page-log.ts          a log line through the page's `logBot`, if the host put one there
  tests/               the module's tests, with the browser's audio classes stubbed
```

Read `types.ts`, `tap.ts`, then `page-recording.ts`: it is the whole story, from the first audio to the final chunk. `mixer.ts` and `chunker.ts` do not know each other.

## What it does when things go wrong

| Situation | Behaviour |
|---|---|
| The host's `onChunk` throws or returns false | The chunk is lost and logged; the next one still goes. The receiver sees the gap by `chunkSeq`. |
| The lost chunk was chunk 0 (it carries the WebM header) | The kept header is put in front of the next chunk, so the master still plays. |
| No audio on the page yet | The tap keeps scanning and starts recording at the first stream, however late. |
| All audio ends (the meeting is closing) | The recorder is flushed at once, so the last seconds become a chunk before the page goes away. |
| The audio context, the recorder or the page's playback fails, or chunks stop coming | Playback is started again and a new context and recorder go on, as often as it takes until `stop()`. The sequence continues; each part is a webm of its own, and `part` says how long nothing was recorded and why. |
| Nothing was being recorded when the meeting ended | The final chunk says since when, and why (`stopped`). |
| The browser supports none of the audio types | The browser's own default type is used; if it refuses a recorder at all, that is logged and recording does not start. |
| The final chunk is not handed over within 10 s of `stop()` | `stop()` resolves anyway. |

A ready stream passed as `stream` is recorded as it is, without restarts.

## Verify

```bash
pnpm --filter @vexa/record-chunker build
pnpm --filter @vexa/record-chunker test
```

The tests stub the browser's audio classes. The live path shows only in a real meeting.
