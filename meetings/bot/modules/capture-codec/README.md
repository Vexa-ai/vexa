# @vexa/capture-codec

**One idea:** one way to put captured audio and meeting events on a wire, so a bot and a browser extension produce the same bytes.

Whoever captures (the bot inside a meeting, the extension in a tab) stamps the capture time into every frame; whoever receives uses that time as is and never stamps its own. Pure functions, no dependency, and held byte for byte to committed vectors.

These frames ride one WebSocket:

| Frame | Kind | Layout |
|---|---|---|
| audio, no name | binary | `Int32 track` · `Float64 ts` · `Float32 pcm…` |
| audio, named | binary | `Int32 track with the high bit set` · `Float64 ts` · `Int32 nameLen` · `UTF-8 name, zero-padded to 4 bytes` · `Float32 pcm…` |
| event | text | `JSON.stringify(MeetingEvent)` |
| recording chunk | binary | `Int32 'REC1'` · `Int32 seq` · `Int32 isFinal` · `Int32 format` · `media bytes…` |

All integers and floats are little-endian. A receiver tells the binary frames apart by the first four bytes: `REC1` is a recording chunk, the high bit is a named audio frame, anything else is an audio frame without a name. Real track ids are 0 to 1000, so the three never collide.

## Files

```
src/
  index.ts              the front door: everything a caller may import
  capture-v1.ts         what crosses from capture to the pipeline: an audio chunk, a meeting event, the sink that takes both
  audio-frame.ts        an audio chunk as bytes and back
  event-frame.ts        a meeting event as JSON text and back
  recording-chunk.ts    a piece of the meeting's recording as bytes and back
  contracts/            capture.v1 for someone writing a sender in another language, and its examples
  tests/                frames against the committed examples, both directions; recording chunks round-trip
```

Read `capture-v1.ts` (what is carried), then the three frame files (how each is written). They import only types from it. Nothing imports Node or any package, so the same build runs in the bot, the desktop app and the extension.

## Verify

```bash
pnpm --filter @vexa/capture-codec build
pnpm --filter @vexa/capture-codec test
npx tsx src/contracts/golden/generate.mjs --check    # the committed examples are what the codec writes
```
