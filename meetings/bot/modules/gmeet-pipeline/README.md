# @vexa/gmeet-pipeline

One idea: every speaker arrives on a channel of their own, so each channel is transcribed on its own and the
name the capture bound to it is carried, never guessed. In: frames of `gmeet-capture.v1` from [gmeet-capture](../gmeet-capture/), on the [`capture.v1`](../capture-codec/src/contracts/capture-v1.md) wire (channel, name, audio,
capture time). Out: `transcript.v1` segments and live drafts, to a sink the host supplies.

Captured audio is never lost quietly: it ends up transcribed, judged silent, too short to send, or marked as a
missing range with its capture time and the reason.

While an overloaded service keeps a finished window waiting, no draft and no second recognition is sent: the service's
free slots go to the windows that are owed.

## Files

```
src/
  index.ts                     the door: everything a host may import
  log.ts                       the logger the host may replace
  contracts/transcript-v1.ts   typed view of the sealed transcript.v1 schema, and the sink port
  pipeline/gmeet-pipeline.ts   createGmeetPipeline: a channel's frames become turns, turns become named segments
  pipeline/lost-words.ts       whether the second recognition of a group left out words already shown
  pipeline/read-on.ts          the audio such an answer did not read, sent once more by itself
  speaker-streams/manager.ts   SpeakerStreamManager: one sliding window of audio per turn, confirmed piece by piece
  hallucinations/              text the service invents for audio with no speech: the filter, the lists, the harvester
```

Read `pipeline/gmeet-pipeline.ts` first: it is the lane, from a frame to a segment. Each folder's tests are in its own `tests/`.

## Settings a host other than the browser needs

- `callbackStampedFrames`: every frame carries the time of its capture callback (Zoom's audio per participant). Gaps, segment times and cuts are then read from the frames' own stamps, because late or lost callbacks space them wider than the audio they carry.
- `speakerSource: null` and `channelKey`: the transcript carries a participant's meeting identity in `speaker_key`, and no browser source. The browser's defaults are `glow-bound` and `ch-<channel>:<turn>`.

## Relation to the shared buffer

[`@vexa/transcribe-buffer`](../buffer/) holds a window of its own for Teams. `src/speaker-streams/tests/gmeet-compatible-buffer.parity.test.ts` holds the two to the same observable behaviour.

## Verify

```bash
pnpm --filter @vexa/gmeet-pipeline build
pnpm --filter @vexa/gmeet-pipeline test
```

`pipeline-conformance.test.ts` checks every segment against the sealed schema. `pipeline-realstt.live.test.ts` sends known clips to a live service and is skipped without `VEXA_TX_KEY` and `EVAL_CACHE`.
