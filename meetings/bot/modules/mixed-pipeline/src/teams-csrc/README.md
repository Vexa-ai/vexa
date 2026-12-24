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
  ownership.ts        when each source was audible, and why a row's time does not fit inside it
  stt-outage.ts       a failed transcription request is kept and sent again; what is given up, or unanswered when the bot stops, is recorded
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

- One rule decides which pauses a turn spans: the gap between routed frames, in `pipeline.ts`. Lookback fills part of a pause, so a turn outlives a silence of up to `onsetGapMs` + `lookbackMs`. The ownership check takes the turn as it is and sets no limit of its own.
- During overlap every audible lane receives the same mixed frame. The audio cannot be separated, so two lanes may transcribe the same words. That is detected and counted; both rows stay verbatim and no owner is chosen.
- Source events and audio frames arrive on independent callbacks. An "on" event can arrive after its audio; a bounded ring recovers that onset once.
- A new source that appears inside an established one is held for a short time before it gets a lane; if it disappears first, it was transport flicker and receives no audio.
- Diagnostic contest notation (`markTeamsWordContests`) is for evaluation only and never enters a public row.

## Contested words

Teams supplies one decoded mixed stream, not audio per CSRC, so two virtual channels that are active
together can both transcribe the same words. A phrase counts as contested only when rows from
different CSRCs meet all three conditions:

1. their routed audio intervals overlap;
2. their normalized text holds the same contiguous phrase, above the configured threshold; and
3. the Whisper word times of that phrase are close enough across the two windows.

This detects a duplicate; it does not identify a speaker. Missing or distant word times mean no
contested pair, never a wider interval. Transport continuity, transcript context, Whisper confidence,
row length and CSRC coverage are not used to pick an owner: both channels may hold bit-identical
audio, so each of these can favour the wrong speaker.

**Open design point: an acoustic resolver.** Ownership could be decided from the voice, per meeting,
after detection and before publication, without changing the shared window:

- *Reference voices.* For each CSRC, average speaker embeddings over windows where that CSRC alone is
  active, away from its onset and from any contested phrase, with enough voiced audio. Require at least
  three windows from distinct turns that agree. Keep them in memory only and drop them when the meeting
  ends; recognising a voice across meetings is out of scope.
- *Contested cut.* Use the phrase's word times to cut a short piece of the mixed audio. Embed it only
  if it holds one stable voice.
- *Resolve or abstain.* Assign an owner only with enough voiced audio, stable references, a minimum
  similarity and a margin over the runner-up larger than the spread of the references. Otherwise keep
  both rows as they are.

Before it can affect a transcript, an evaluation has to show that held-out clean windows recover their
own CSRC, that swapping the reference labels swaps the assignment, that short, similar or overlapping
voices abstain, and that nothing outlives the meeting.
