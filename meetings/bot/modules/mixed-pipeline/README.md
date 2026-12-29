# mixed-pipeline

**One idea:** a meeting arrives as one mixed audio stream; this module turns it into a transcript where each piece has a speaker's name.

It never embeds, clusters or fingerprints a voice. Where a turn is cut comes from a turn source. Who spoke it comes from what the platform shows: lit tiles, captions, the roster, and the transport's own source ids. When that is not enough, the piece is published as "Speaker" and repainted in place if a name is earned later.

Depends on `@vexa/transcribe-buffer` (agreement between passes), `@vexa/transcribe-whisper` (the speech-to-text client) and the segmentation model's runtime. It imports no other module's internals; the repository's import check holds that.

## Two paths, one door

```
Microsoft Teams     capture ─► teams-csrc/   a lane per transport source ─► naming/ ─► transcript
Zoom, Jitsi, a tab  capture ─► transcriber/  ─► turns/   where a turn starts and ends
                                             └► naming/  who spoke it               ─► transcript
```

Everything a host uses is exported from `src/index.ts`. That door loads the segmentation model's runtime, which takes memory and time at the start. So two folders have a door of their own that loads no model: `@vexa/mixed-pipeline/naming` for names and `@vexa/mixed-pipeline/teams-csrc` for the Teams lane. Code that runs at the start of every bot uses those two, and the mixed lane loads the main door only when it starts. `src/teams-csrc/tests/model-free-import.test.ts` holds the two free of the model. Nothing outside the module imports any other path.

## Files

```
mixed-pipeline/
  src/
    index.ts                      the single door: every exported name
    transcriber/                  the mixed lane: one stream in, named segments out
      index.ts                    the folder's door
      chunked-transcriber.ts      wires the parts; the host-facing surface
      callbacks.ts                what the host gives the lane and what it gets back (types)
      settings.ts                 every tuning number, its environment variable and default, in one table
      audio-ring.ts               the last two minutes of audio; exact spans are cut from it, each with its times
      turn.ts                     a turn and what is remembered about it; the queue's items
      heartbeat.ts                once a second: what the open turn needs (tick, roll, nothing)
      missed-edge.ts              audible audio with no turn open: when to open one without a boundary
      spine-switch.ts             which turn source is listened to, and when that changes
      confirm-loop.ts             resubmit the unconfirmed window; stable text confirms, the rest is a draft
      turn-naming.ts              who spoke a turn, and what a late name changes
      verdict-start.ts            when the speaker began whom a late verdict of the platform names
      word-owner.ts               who said each word, by the transport or by the platform's verdict on who speaks
      published.ts                what went out under which name, so a late name repaints it
      stt-retry.ts                a refused closing window is retried, then recorded as missing
      output-gates.ts             speech-to-text output the lane will not publish
      hallucination-gate.ts       names the rule that condemns invented text
      hallucinations/             this lane's phrase list (data) — see its README
    turns/                        where a turn starts and ends
      index.ts                    the folder's door
      turn-source.ts              what a turn source is (types) and the overlap rule
      pyannote-turn-source.ts     the segmentation model's boundaries as turn edges
      csrc-turn-source.ts         the transport's audible-source set as turn edges
      pyannote-segmenter.ts       streaming wrapper around the model: frames in, boundaries out
      powerset-boundaries.ts      from per-frame classes to boundaries (pure)
      onnx-threads.ts             how many threads the model may use inside a container
    naming/                       who is speaking — see src/naming/README.md
    teams-csrc/                   the Microsoft Teams path — see src/teams-csrc/README.md
    replay/                       run the real lane offline
      index.ts                    the folder's door
      tape-replay.ts              command: replay a captured tape and report what it measured
      clean-audio-replay.ts       command: run the lane over a clean recording
      tape-files.ts               reads a tape and the files beside it
      durable-rows.ts             the rows a collector would hold after the run
      replay-report.ts            duplication, attribution, transcript, caption agreement
      stt.ts, command-line.ts     the two commands' speech-to-text and options
      virtual-clock.ts            a clock driven by the tape, so a replay takes seconds
```

Dependencies point one way: `transcriber/` uses `turns/` and `naming/`; `teams-csrc/` uses `naming/`, the types of `turns/`, and the phrase rule and missing-range type of `transcriber/`; `replay/` uses the door. `turns/` and `naming/` use nothing else in the module.

## Reading order

1. `src/index.ts` — the two paths and every exported name.
2. `transcriber/chunked-transcriber.ts` — the lane in one screen: what is fed, what is asked, how it ends.
3. `turns/turn-source.ts`, then `csrc-turn-source.ts` — what a turn is and the overlap rule.
4. `transcriber/confirm-loop.ts` and `heartbeat.ts` — how text becomes confirmed, and when.
5. `transcriber/turn-naming.ts`, then `naming/README.md` — how a turn gets a name.
6. `transcriber/stt-retry.ts` — what happens to audio that could not be transcribed.
7. `teams-csrc/README.md` — the Teams path.

## How the lane works

- **Audio** goes into the ring and to both turn sources. Nothing else reads frames.
- **A turn source** says "a turn opened at t0" and "it closed at t1". The lane puts these on one queue and applies them strictly in order, one speech-to-text call at a time.
- **Confirmation.** Each pass resubmits the open turn's unconfirmed window. Leading text that is stable across passes is confirmed and published; the tail is a draft. A closing pass confirms everything left.
- **The heartbeat** resubmits the open turn every two seconds, rolls a long monologue so it confirms without waiting for a pause, and commits a draft that has gone quiet. A roll continues the same speaker on the same track.
- **A hint names, and never cuts.** A hint arrives behind the speech it names, and a cut placed by it lands inside a word, which both windows then lose. Where the hint is the server's own verdict on who speaks (Jitsi's dominant speaker), a host sets `hintIsVerdict`. That verdict comes 0.3 to 1.5 s after the voice, by no fixed lag, so the lane looks in the sound for the pause in which the speaker changed; where nobody paused it takes a second before the hint (`verdict-start.ts`). The segmentation model finds no edge when somebody takes over without a pause, so a finished segment is then split by its word times where the speaker changed (`word-owner.ts`). A stretch of one or two words, and a segment without word times, keep the turn's name. A short turn by a new name is then a real reply, so it is not held back.
- **Overlap.** Two people audible at once are in the same samples. That span is its own contested turn and is published unattributed, never merged into one speaker.
- **Failure is loud.** A refused window is retried and then recorded as a missing range with its reason. One that waits for its retry when the meeting ends is sent at once, one time. A suppressed segment is reported. A change of turn source is one observation.

## The segmentation model

`onnx-community/pyannote-segmentation-3.0`, run in the process. It is downloaded on first use and kept; the bot's image carries it and names its folder in `VEXA_HF_CACHE`. The Teams path never loads it.

## Settings

All in `transcriber/settings.ts` (`SETTING_TABLE`): the setting, its environment variable (`VEXA_*`), its default. Three live elsewhere because they belong to one part: `VEXA_CSRC_HYSTERESIS_MS` and `VEXA_CSRC_DEATH_MS` (`turns/csrc-turn-source.ts`), `BOT_ONNX_THREADS` (`turns/onnx-threads.ts`), `VEXA_MIXED_HALLUCINATION_GATE` (`transcriber/hallucination-gate.ts`).

## Tests

```bash
pnpm --filter @vexa/mixed-pipeline build
pnpm --filter @vexa/mixed-pipeline test
```

Each folder's tests are in its own `tests/`. All are offline: an injected cut source and a stub speech-to-text, no model, no network. The test command also runs those of the evaluation viewers in `meetings/shared/checks/eval/mixed-ui`.

| Test | In | Proves |
|---|---|---|
| `confirm-loop.golden.test.ts`, `pending-stability.test.ts`, `never-lose-tail.test.ts`, `stop-mid-turn.test.ts`, `silence-not-captured.test.ts`, `ending-context.smoke.test.ts`, `gap-reclaim.test.ts`, `priority.smoke.test.ts`, `concurrency.smoke.test.ts` | `transcriber/tests/` | the confirm loop and the queue |
| `missing-window.test.ts`, `deaf-lane.test.ts`, `text-only-stt.smoke.test.ts` | `transcriber/tests/` | refused windows and missing ranges |
| `hallucination-gate.test.ts`, `hallucinations-are-subset.test.ts` | `transcriber/tests/` | the gate and its phrase list |
| `lane-settings.test.ts` | `transcriber/tests/` | a setting is read when the lane starts, not when the module loads |
| `naming.smoke.test.ts`, `claim.smoke.test.ts`, `claim-contested.smoke.test.ts`, `flicker.smoke.test.ts`, `takeover.test.ts`, `handover-name.smoke.test.ts`, `recency-tie.smoke.test.ts`, `hint-outcome.smoke.test.ts`, `short-ui-switch.smoke.test.ts`, `reattribute.smoke.test.ts` | `transcriber/tests/` | `turn-naming.ts` through the whole lane |
| `turn-source.smoke.test.ts`, `csrc-spine.smoke.test.ts` | `turns/tests/` | the two turn sources and the switch between them |
| `onnx-threads.test.ts` | `turns/tests/` | the thread cap |
| `virtual-time-equivalence.test.ts` | `replay/tests/` | a replay on the tape's clock takes the same branches as a live run |
| `track-namer.smoke.test.ts`, `source-name-correlator.test.ts`, `hint-evidence.smoke.test.ts` | `naming/tests/` | see its README |
| `pipeline.test.ts`, `stt-outage.test.ts`, `channelizer.test.ts`, `contested-words.test.ts` | `teams-csrc/tests/` | see its README |
