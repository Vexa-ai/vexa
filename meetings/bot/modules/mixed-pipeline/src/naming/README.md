# naming — who is speaking

One idea: **the audio side knows WHEN somebody spoke and never WHO; the meeting's UI knows WHO and is late and noisy about WHEN.** This folder joins the two, and refuses to guess: a speaker without proof is published as a stable `Speaker A/B/C`, never as a person.

Nothing here cuts audio, transcribes, or publishes rows. It answers one question for its callers: "what label does this track (or this turn) carry right now?", and tells them when an earlier answer changed so they can repaint.

## Three namers, one per kind of key

| Namer | Key it names | Used by | How it decides |
|---|---|---|---|
| `TrackNamer` | a transport track (an RTP source id, stable for the meeting) | the Teams per-source path, the transport turn source | a name is earned once per track from spans where exactly one track was audible and exactly one name was lit |
| `ClusterNameBinder` | a segmentation turn (a provisional id from the waveform) | the segmentation lane (Jitsi, a captured tab) | the name lit during the turn's own time window, else the turn's earlier majority, else provisional |
| `correlateSourcesToNames` | any opaque source, over a whole call | offline evaluation | co-activity of intervals, with the UI lag scanned rather than assumed |

## Files

```
naming/
  index.ts                  the door: the names other folders import
  track-namer.ts            the track namer: inputs in, labels out; wires the parts below
  thresholds.ts             every bar a name must clear, as one table (env var, default, meaning)
  human-names.ts            which display names can never be a person (placeholders, our own bot)
  roster.ts                 who is in the room: sightings, canonical casing, when the list can be trusted
  coincidence.ts            the evidence: time when exactly one track was audible and one name was lit
  verdict.ts                the three ways a track gets a name: earned, successor, elimination
  tile-testimony.ts         what the tiles said around one instant (tie-breaks for contested spans)
  speaker-labels.ts         the fallback label: Speaker A, B, C by first-heard order
  hint-turns.ts             the UI's hints as per-name lit intervals, lag-corrected (segmentation lane)
  cluster-name-binder.ts    the segmentation lane's namer: a turn's window against the hint turns
  source-name-correlator.ts whole-call correlation of sources to names
```

## Reading order

1. `thresholds.ts`: the bars, in one screen.
2. `track-namer.ts`: the public surface (what goes in, what comes out).
3. `coincidence.ts` then `verdict.ts`: how evidence accrues and when it is believed.
4. `roster.ts` and `human-names.ts`: what makes elimination safe, and what switches it off.
5. `cluster-name-binder.ts` with `hint-turns.ts`: the segmentation lane.

## Rules that hold everywhere in this folder

- Unknown stays unknown. No path returns a name it did not prove.
- A name belongs to one track. A second track gets it only as a strictly later successor, decided at the end of the meeting.
- An accepted name is repainted onto what the track already published, through the caller's `onNamed`; nothing here touches rows.
- A placeholder ("Guest", "Unknown user") or our own bot's name is never a speaker, on any path.

## Tests

`tests/` holds this folder's own tests. Several more drive the whole transcriber to observe naming; they stand with it, in `../transcriber/tests/`.
