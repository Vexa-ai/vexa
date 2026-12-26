# meetings/shared/checks/eval — live and offline evaluation of the meetings domain

The meetings domain's L4 in the validation pyramid (L1 contract → L2 unit → L3 integration → L4
live+eval, `shared/docs/docs/governance/architecture.mdx`): a real meeting, scored. Beside it, tools to debug a
transcript offline from a recorded signal.

| Part | What it is |
|---|---|
| `bin/eval.sh`, `src/` | the harness: speaker bots, scoring, replay and debugging (this page) |
| [`BASELINE.md`](BASELINE.md) | recorded scores per lane that later runs must not regress (`gate:eval-baseline`) |
| [`COUNTING-FIXTURES.md`](COUNTING-FIXTURES.md) | an offline 1..N counting oracle through TTS, STT and the collector |
| [`call-e2e/`](call-e2e/) · [`voice-note-e2e/`](voice-note-e2e/) | end-to-end runs of a call and of a voice note, on a Docker host |
| [`mixed-ui/`](mixed-ui/) | viewers and replay tools for the Teams CSRC lane |
| [`namer-corpus/`](namer-corpus/) | replays recorded attribution inputs through the speaker namer and scores it |
| [`replay-fixture/`](replay-fixture/) | small committed fixtures for the offline checks |

## Commands — `./bin/eval.sh <cmd>`

| Command | What it does | Needs |
|---|---|---|
| `launch` | sends the speaker bots into a meeting, staggered | settings file, a person |
| `drive` | makes the admitted bots speak a timeline; writes `truth.jsonl` | settings file, a person |
| `judge` | scores the transcript against that truth | settings file |
| `noise` | one bot plays short noise bursts, to provoke active-speaker flicker | settings file, a person |
| `corpus` | regenerates the clip pools (`FORCE_REGEN=1`) | settings file with `DG_KEY` |
| `observe [platform] [native]` | watches a session live: forming, confirmed, lost, hijacked | a local desktop |
| `replay <signal.jsonl>` | feeds a recorded signal into the desktop ingest at its original pace (`SPEED`, `REPLAY_PLATFORM`, `REPLAY_NATIVE`) | a local desktop |
| `analyze <platform> <native>` | scores one transcript: mid-sentence cuts, duplicates, unbound speakers, wrong names, hijacks; one `SCORE` line | a local desktop |
| `capture <signal.jsonl>` | checks the recorded signal itself: which channels arrived, silence, stalls | the file |
| `benchmark <signal.jsonl> [platform] [native]` | re-transcribes the whole recording and compares: recall, lost and misplaced spans; one `BENCH` line | a local desktop, STT |
| `replay-test` | the deterministic offline replay (`gate:replay`) | nothing |
| `flag-test` | the offline flag → store → replay-routing check | nothing |

"A local desktop" is [`@vexa/desktop`](../../../desktop): ingest on `ws://localhost:9099`, transcripts
on `http://localhost:8056`. STT is `TRANSCRIPTION_SERVICE_URL` and `TRANSCRIPTION_SERVICE_TOKEN`.

## Score a live meeting

Speaker bots join a real meeting and speak known clips on a timeline you set, logging who said what and
when. The captured `transcript.v1` is then scored against that truth. The leakage check reads the
content (a clip says *"Boris here…"*), so it holds under inexact overlap timing.

The settings file and the clips are never committed. By default the settings file is
`meetings/shared/checks/eval/secrets.env`, which git and the image builds ignore; `SECRETS` names another path:

```bash
cd meetings/shared/checks/eval
cp secrets.env.example secrets.env     # then fill it in (or keep it elsewhere and export SECRETS)
export EVAL_CACHE                      # EVAL_CACHE: the directory of generated clips
./bin/eval.sh launch
GAP_MEAN=-0.5 DURATION_S=180 ./bin/eval.sh drive
./bin/eval.sh judge
```

The dials are environment variables; change one at a time to compare runs. Speakers: which `TOK_*` are
set. Overlap: `GAP_MEAN` (lower or negative means more overlap). Clip length: `LEN_*`, when the clips are
generated. Also `DURATION_S` and `STAGGER_S`.

`judge` reports three metrics:

1. **Completeness** — was each spoken turn transcribed at all, under any name?
2. **Leakage** — does a segment's content name a speaker other than its label?
3. **Attribution** — of the named segments, how many carry the true speaker, and how many are unknown?

The harness uses only the public API, so it runs against any deployment:

| Step | Endpoint |
|---|---|
| launch | `POST /bots` `{platform, native_meeting_id, bot_name, language, task}` |
| admission | `GET /bots` → `[{native_meeting_id, status}]` |
| drive | `POST /bots/{platform}/{native}/speak` `{audio_base64, format, sample_rate}` |
| read | `GET /transcripts/{platform}/{native}` → `{segments: [transcript.v1]}` |

Use test accounts of your own and keep the staggered launches: a burst of joins from one address gets
the bots refused.

## Debug a transcript offline

1. **Record.** A bot started with `VEXA_CAPTURE_SIGNAL=1`, or for an account or deployment where signal
   capture is on, stores what it captured as [`captured-signal.v1`](../../contracts/captured-signal.v1).
   `replay` also reads the older `capture.v1` tapes.
2. **Check the signal.** `capture` first: a silent or missing channel is a capture fault, not a pipeline
   one.
3. **Reproduce.** `replay` the file into a local desktop, then `analyze`. The file is the regression
   test.
4. **Fix and repeat.** Mid-sentence cuts and duplicates should fall without new unbound speakers or
   merged ones. Cuts are fixed in the segmenter ([`mixed-pipeline`](../../../bot/modules/mixed-pipeline)), not by
   merging text afterwards: by then Whisper has already seen the broken context.
5. **Check for loss.** `benchmark` compares the live transcript with a full re-transcription. On clips
   that repeat, a repeated phrase can hide a loss in the overall recall; read the `misplaced` count and
   the `LOST` lines of `observe` as well.

Many short segments are not a defect in themselves: in a lively call about half the turns are three
words or fewer.

## Steps that need a person

An automated run cannot do these, so stop and wait for them:

- **Capturing from the extension.** Join the meeting in Chrome, in the web client. Click the Vexa
  toolbar icon on that tab and press Start. Only that click grants the tab's audio, and it is lost on
  every reload of the tab or the extension; without it the session shows hints and no audio.
- **Admitting bots.** Let the `spk-*` bots in from the lobby as they appear.

## Offline checks

The three that need no meeting, model or server, from the repository root:

```bash
pnpm --filter @vexa/bot run replay        # replays the committed signal through the real pipeline
node meetings/shared/checks/eval/flag.test.mjs     # flagged-issue.v1 → store → replay route
node meetings/shared/checks/eval/launch.test.mjs   # launched bots may speak
```

`replay` runs the fixture twice with a fixed STT stand-in and asserts identical output, the expected
speaker order and conformance to `transcript.v1`.

To file defects from a transcript as [`flagged-issue.v1`](../../contracts/flagged-issue.v1) records that
point at the signal they came from:

```bash
FLAG_SIGNAL=<signal.jsonl> ./bin/eval.sh analyze <platform> <native> --flag-issues
```

## What stays out of the repository

The settings file, clips, recorded signals, `truth*.jsonl` and any transcript of a real meeting. The
harness is not a workspace package; run it directly.
