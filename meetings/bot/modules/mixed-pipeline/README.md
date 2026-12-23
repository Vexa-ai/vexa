# @vexa/mixed-pipeline — platform-specific transcription over one mixed capture

_meetings/ · module · `mixed-capture.v1` (one mixed audio stream + platform hints) → transcript segments._

Zoom, MS Teams, the in-tab extension and bot tab-audio all deliver **one mixed
audio stream** — every speaker muddled together, no pre-mix PCM per participant.

## Microsoft Teams production path

Teams also emits CSRC activity edges from the RTP mixer. The live bot selects
[`TeamsCsrcGmeetPipeline`](src/teams-csrc-gmeet-pipeline.ts), which turns those edges into
CSRC-owned virtual channels with [`TeamsCsrcChannelizer`](src/teams-csrc-channelizer.ts). The same
mixed PCM is routed only to the CSRC owners active at that moment; genuine overlap may therefore
feed more than one virtual channel. Each channel uses the shared faithful Google Meet window
([`buffer`](../buffer/) LocalAgreement, prompt feedback, full-text fallback and timeout flush), and
[`TrackNamer`](src/track-namer.ts) earns the CSRC-to-display-name binding from Teams evidence.
After confirmation, [`teams-contested-word-marker.ts`](src/teams-contested-word-marker.ts) detects
phrases proven duplicated by routed-audio overlap, matching text, and nearby Whisper word times.
The unresolved-pair count stays in pipeline telemetry, both rows keep their verbatim confirmed text,
and the pipeline does not choose a winner (see [Contested words](#contested-words)). CSRC diagnostic
notation is evaluation-only ([`eval/mixed-ui`](../../../shared/checks/eval/mixed-ui)) and never enters the API, the
clients or exports.

There is **no Pyannote, diarization, clustering, embedding, or voiceprint in the Teams path**.
Pyannote remains packaged only because Zoom/Jitsi still use the legacy lane; deleting it from those
platforms is a separate change.

### Contested words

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

## Legacy Zoom/Jitsi path

Without a proven transport-identity path, the cut is **derived**:
[`PyannoteSegmenter`](src/pyannote-segmenter.ts) runs
`onnx-community/pyannote-segmentation-3.0` in-process (via
[`@huggingface/transformers`](https://www.npmjs.com/package/@huggingface/transformers)
+ [`onnxruntime-node`](https://www.npmjs.com/package/onnxruntime-node)) and emits a
boundary on every speaker-set change. That boundary is the **only** cut signal —
**cut-only, no diarization, no clustering, no embeddings.** Contrast
[`gmeet-pipeline`](../gmeet-pipeline/) (separate channels, names bound at capture, no
ONNX).

Each legacy segmentation **turn** is transcribed over the shared engine
([`buffer`](../buffer/) LocalAgreement confirm + [`whisper`](../whisper/) transcription.v1,
injected). Names are **derived too**, but cheaply:
A start-hint for a NEW name can also CUT the open turn (`hintCutsTurns`, on where the hint is the
server's own voice verdict for a named participant — Jitsi's dominant speaker): the segmenter finds no edge
when a speaker takes over without a pause or with a similar voice, and the takeover's first words would
otherwise commit under the previous name. The cut lands `hintCutLagMs` before the hint; the turn it
opens — and every other turn on such a platform — is not held by the short-UI-switch guard, whose
premise (a tile flip with no acoustic backing) is the opposite of a hint that IS the edge; on Jitsi
every "Speaker" row after a quick switch was that guard. A turn is named over the audio it
TRANSCRIBED (reclaimed start → last STT window end), not its bare segmenter span: a turn opened and
closed in one instant still carries seconds of speech, and a name looked up over its empty span found
nothing but slack. A fragment under 1.5 s the confidence gate still leaves unnamed at close takes the
name with the most lit time over it on such platforms.
[`ClusterNameBinder`](src/cluster-name-binder.ts) picks the max-overlap **lit hint**
over the turn span (`recordHint` — Zoom active-speaker DOM, Teams captions /
voice-outline), each lag-corrected. A turn with no overlapping hint yet publishes
provisionally under its segmentation id and is **repainted in place** (same segment
ids) when a later hint window-matches or late-box-claims it. The host wraps the
emitted segments into the bus envelopes.

## Surface
`TeamsCsrcGmeetPipeline` · `TeamsCsrcChannelizer` · `TrackNamer` ·
`ChunkedTranscriber` · `PyannoteSegmenter` · `ClusterNameBinder` · types
`ChunkedTranscriberCallbacks`, `ChunkSegment`, `BoundarySource`, `BoundaryEvent`,
`PyannoteSegmenterConfig`, `HintKind`, `HintEvent`.
Front door: [`src/index.ts`](src/index.ts).

## Verify
```bash
pnpm --filter @vexa/mixed-pipeline build
pnpm --filter @vexa/mixed-pipeline test
```
The goldens are fully **offline and model-free** — each test injects its own
segmenter (`makeSegmenter`) and a scripted/stub Whisper, so the ONNX model is never
loaded and there is no network:
- `confirm-loop.golden.test.ts` — pins the LocalAgreement-3 confirm/pending/prompt/id
  loop (the shared `@vexa/transcribe-buffer` behavior) with a scripted stub Whisper.
- `../../../shared/checks/eval/mixed-ui/*.test.mjs` — the evaluation viewers' server, URL guard, timeline and
  contested-phrase display.
- `teams-contested-word-marker.test.ts` — pins the evaluation-only exact, symmetric diagnostic and
  its routed-overlap/word-time negative controls.
- `teams-csrc-gmeet-pipeline.test.ts` — proves the production Teams publish callback keeps confirmed
  text verbatim while telemetry counts the unresolved pair and the shared GMeet-compatible buffer
  remains unchanged.
- `naming.smoke.test.ts` — a hint name binds to a segmentation turn (hints-only namer).
- `claim.smoke.test.ts` — late-box claim: a turn that finalized provisionally is
  repainted to the speaker whose box lit within `CLAIM_WINDOW_MS`.
- `priority.smoke.test.ts` — a stale open hint decays so a lingering previous speaker
  can't out-vote the new one.
- `concurrency.smoke.test.ts` — overlapping/queued speakers don't erase each other.
- `flicker.smoke.test.ts` — sticky attribution: a brief flicker hint can't flip an
  already-attributed turn.
- `hint-evidence.smoke.test.ts` — weak active-speaker evidence (a brief switch that
  covers little of a long turn) leaves the turn provisional instead of stamping a
  likely-wrong name; sustained hints still bind.
- `ending-context.smoke.test.ts` — speech-end cuts send a small trailing context pad
  to STT so final words survive, while transcript timestamps stay clipped to the
  committed speech boundary.
- `text-only-stt.smoke.test.ts` — the minimum custom-STT response (`text` without
  provider timestamps) spans the submitted speech window and remains publishable.
- `short-ui-switch.smoke.test.ts` — a short isolated Zoom/Teams UI speaker switch
  right after a different speaker stays provisional rather than stamping a wrong name;
  a longer turn by the new speaker still binds.

For the legacy Zoom/Jitsi path, `PyannoteSegmenter.create` lazy-downloads the segmentation model
from Hugging Face on first use (cached thereafter). Teams never constructs it. The remaining live
path (real platform page audio → selected platform spine → real STT) is the bot's job.
Covered by `gate:node`, `gate:isolation`, `gate:exports`, `gate:readme`.
