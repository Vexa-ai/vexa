# Counting fixtures — an offline oracle for the transcript pipeline

The live harness in [`README.md`](README.md) drives real bots. This one needs no meeting and no person:
it generates speakers who count 1, 2, 3, … and pushes that through the real transcript pipeline. The
content at every position is known, so a missing number is a drop, a wrong speaker is a mislabel and a
number out of order is a segmentation fault, and each loss is attributed to one stage.

## Stages

```
stage 1 audio      text to speech                → 1-audio/turnNNN.wav
stage 2 STT        the transcription service     → 2-stt.jsonl
stage 3 segments   transcript.v1 with speakers   → 3-segments.jsonl   (speakers assigned, not detected)
stage 4 collector  meeting-api consumes transcription_segments
stage 5 stream     tc:meeting:{meeting_id}       ← the deterministic check stops here
stage 6 copilot    notes and cards               (depends on the model's timing; not a gate)
```

Stages 1–3 are real speech and real STT; the speaker labels are the oracle, so nothing here tests live
capture or speaker detection.

## Scenarios

`silence` (clean turns with a gap) · `overlap` (turns overlap at the boundary) · `dynamic` (switches every
one or two numbers) · `continuation` (one speaker across a short gap) · `solo` (one speaker, the control).

## Run it

`$FIXTURES` is the fixture store; the audio is large. The scripts default to `meetings/shared/checks/eval/fixtures`,
which git ignores, and `EVAL_STORE` or `--store` names another directory. Generation needs
`DG_KEY` for speech synthesis, `VEXA_TX_URL` for the address of the STT endpoint and `TX_KEY` for its token.

```bash
cd meetings/shared/checks/eval

# 1. Generate a fixture: speech → STT → store. manifest.json records missing, duplicated and
#    out-of-order numbers and the STT recall.
python3 src/counting_fixture.py --scenario silence --n 20 --speakers A,B --store "$FIXTURES"

# 2. Replay its segments through the collector and report loss by stage. Needs a running compose
#    stack: entries are signed for their meeting as a bot signs them (src/segment_bus.py, inside the
#    meeting-api container); the collector drops unsigned ones.
python3 src/counting_matrix.py "$FIXTURES/google_meet/count-silence-1to20"

# 3. The same through to the copilot's notes and cards. Slower.
python3 src/counting_replay.py --fixture "$FIXTURES/google_meet/count-silence-1to20"
```

A fixture directory holds `1-audio/*.wav`, `2-stt.jsonl`, `3-segments.jsonl`, `truth.jsonl` and
`manifest.json`.

Read a result in two parts. **STT recall** is lost at stage 2 and says how the model copes with the
scenario. **Downstream** must be lossless: every segment that enters stage 3 reaches stage 5 with its
speaker.

## Not covered

- Live capture and speaker detection. The same counting audio in
  [`captured-signal.v1`](../../contracts/captured-signal.v1) form, replayed through the platform's pipeline,
  would cover them; that is not implemented.
- Platforms other than Google Meet. Stages 4–6 carry the platform only as a string.

## Related

- `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/count-channelswitch.test.ts` — a counting oracle on synthetic
  PCM with no STT.
- [`shared/docs/adr/0010-fail-loud-and-attributable.md`](../../../../shared/docs/adr/0010-fail-loud-and-attributable.md) —
  why a loss has to name its stage.
