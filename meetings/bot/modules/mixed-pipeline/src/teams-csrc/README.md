# teams-csrc — the Microsoft Teams path

One idea: **Teams sends one mixed audio stream, and its transport also says which source is audible at each moment. Give every source its own lane, send the mixed audio to the lanes that are audible, and transcribe each lane the way a Google Meet channel is transcribed.**

There is no voice model here: no diarization, no clustering, no embedding, no voiceprint. Who a source is comes from `../naming` (`TrackNamer`). How a lane confirms text comes from the shared transcription window (`@vexa/transcribe-buffer`).

```
mixed PCM + source on/off events + name evidence
   │
   ├─► channelizer      which lanes get this frame (overlap: more than one)
   │       │
   │       ▼
   │   one transcription window per lane and turn  ──► speech-to-text (kept through an outage)
   │       │
   │       ▼
   │   transcript-rows  a row leaves only if its lane owned that time; drafts become durable on a timeout
   │       │
   │       ▼
   │   contest-ledger   counts phrases two lanes both transcribed; changes no row
   │
   └─► TrackNamer       names a lane; rows already published are repainted
```

## Files

```
teams-csrc/
  index.ts            the door
  pipeline.ts         the path itself: inputs, wiring, lifecycle
  channelizer.ts      mixed frames onto the lanes of the sources audible at that moment
  ownership.ts        when each source was audible, and whether a row's time fits inside it
  stt-outage.ts       a failed transcription request is kept and sent again; what is given up is recorded
  transcript-rows.ts  the public rows: stable ids, draft → confirmed, timeout promotion, repaint
  contested-words.ts  detect one phrase transcribed on two lanes (pure)
  contest-ledger.ts   the evidence the detector needs, bounded, and the count of open pairs
```

## Reading order

1. `pipeline.ts`: the constructor is the wiring diagram above.
2. `channelizer.ts`: the only place audio is routed.
3. `ownership.ts` and `transcript-rows.ts`: what may be published, and under which id.
4. `stt-outage.ts`: what happens when speech-to-text is down.
5. `contested-words.ts`, `contest-ledger.ts`: duplicate detection, telemetry only.

## Limits worth knowing before reading

- During overlap every audible lane receives the same mixed frame. The audio cannot be separated, so two lanes may transcribe the same words. That is detected and counted; both rows stay verbatim and no owner is chosen.
- Source events and audio frames arrive on independent callbacks. An "on" event can arrive after its audio; a bounded ring recovers that onset once.
- A new source that appears inside an established one is held for a short time before it gets a lane; if it disappears first, it was transport flicker and receives no audio.
- Diagnostic contest notation (`markTeamsWordContests`) is for evaluation only and never enters a public row.
