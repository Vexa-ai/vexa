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
   │   doubled-words    a confirmed row leaves without the words that are another lane's, or nobody's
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
  stt-outage.ts       a failed transcription request is kept and sent again; what is given up is recorded
  transcript-rows.ts  the public rows: stable ids, draft → confirmed, timeout promotion, repaint
  rows-by-time.ts     the rows around a moment, found without reading the whole meeting
  doubled-words.ts    whose a word is when two lanes heard it, and which words had no sound under them (pure)
  loudness.ts         how loud the mix was, for the last two minutes
  contested-words.ts  detect one phrase transcribed on two lanes (pure)
  contest-ledger.ts   the evidence the detector needs, bounded, and the count of open pairs
```

## Reading order

1. `pipeline.ts`: the constructor is the wiring diagram above.
2. `channelizer.ts`: the only place audio is routed.
3. `ownership.ts` and `transcript-rows.ts`: what may be published, and under which id.
4. `doubled-words.ts`: which words of a row are published.
5. `stt-outage.ts`: what happens when speech-to-text is down.
6. `contested-words.ts`, `contest-ledger.ts`: duplicate detection, telemetry only.

## Limits worth knowing before reading

- One rule decides which pauses a turn spans: the gap between routed frames, in `pipeline.ts`. Lookback fills part of a pause, so a turn outlives a silence of up to `onsetGapMs` + `lookbackMs`. The ownership check takes the turn as it is and sets no limit of its own.
- During overlap every audible lane receives the same mixed frame. The audio cannot be separated, so two lanes may transcribe the same words. A confirmed phrase is published once (below); a draft is published as it is.
- Source events and audio frames arrive on independent callbacks. An "on" event can arrive after its audio; a bounded ring recovers that onset once.
- A new source that appears inside an established one is held for a short time before it gets a lane; if it disappears first, it was transport flicker and receives no audio.
- Diagnostic contest notation (`markTeamsWordContests`) is for evaluation only and never enters a public row.

## One voice, one lane

A lane gets the sound of others: all of it during overlap, 600 ms before its own source began, and
until Teams reports the source quiet, 800 ms after its last sound. The sound is the same on every lane,
so its loudness cannot tell whose it is. `doubled-words.ts` decides by when each source sounded and by
the time of each word.

A lost word is worse than a doubled one. So a word is left out of a confirmed row as another lane's only
when that lane's row holds the same word at the same time, and itself keeps it. Two rows share a phrase
when a sentence of each holds the same words at the same times for as long as both go on; one word heard
differently there, and they are two sentences and both stay. A shared phrase is left out when

1. its source was not sounding and the other was; or
2. both sounded, and the sentence began with the other source: that lane has more of the sentence before
   the phrase, or its mark begins nearer to it.

A word without a time stays. Apart from this, a word is left out when the mix was near-silent under it,
or when its row holds more than anyone says in the sound it had.

The decision is made again when a neighbouring row or a mark changes, so a row can shrink, be withdrawn,
and come back, always under its own id. A name changes no word: rows are only sent again with it.

Two rows are compared once and the result is kept with them, and only rows around the change are looked
at, so the cost does not grow with the length of the call.

What stays doubled is a sentence the two lanes heard differently. When two people talk at once, one lane's answer may hold words of both, or the words of the wrong one.
The marks cannot tell that apart; it needs the voices.

## Contested words

`contested-words.ts` and `contest-ledger.ts` count phrases that two lanes both transcribed, before any
word is left out. A phrase counts only when rows from different sources meet all three conditions:

1. their routed audio intervals overlap;
2. their normalized text holds the same contiguous phrase, above the configured threshold; and
3. the word times of that phrase are close enough across the two windows.

The count is for telemetry only.

**Open design point: an acoustic resolver.** Ownership could be decided from the voice, per meeting,
after detection and before publication, without changing the shared window:

- *Reference voices.* For each CSRC, average speaker embeddings over windows where that CSRC alone is
  active, away from its onset and from any contested phrase, with enough voiced audio. Require at least
  three windows from distinct turns that agree. Keep them in memory only and drop them when the meeting
  ends; recognising a voice across meetings is out of scope.
- *Contested cut.* Use the phrase's word times to cut a short piece of the mixed audio. Embed it only
  if it holds one stable voice.
- *Resolve or abstain.* Assign an owner only with enough voiced audio, stable references, a minimum
  similarity and a margin over the runner-up larger than the spread of the references. Otherwise leave
  the decision to the marks.

Before it can affect a transcript, an evaluation has to show that held-out clean windows recover their
own CSRC, that swapping the reference labels swaps the assignment, that short, similar or overlapping
voices abstain, and that nothing outlives the meeting.
