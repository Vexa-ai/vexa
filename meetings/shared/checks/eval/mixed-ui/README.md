# eval/mixed-ui — viewers for the Teams CSRC lane

Local tools to replay one captured Teams session through the Teams lane of
[`@vexa/mixed-pipeline`](../../../../bot/modules/mixed-pipeline) and look at the result against its audio.
Captured sessions and results stay outside the repository.

| File | What it does |
|---|---|
| `teams-csrc-fixture-eval.ts` | replays a capture through `TeamsCsrcGmeetPipeline` and writes one result file and its WAV slice |
| `teams-csrc-live-replay-server.ts` | replays a capture into the same pipeline on the wall clock and streams what it emits |
| `server.mjs` | serves the pages below and one directory of results |
| `index.html`, `teams-csrc-timeline.mjs` | audio-aligned diagnostic timeline |
| `live.html`, `teams-csrc-live-transcript.mjs`, `teams-csrc-pipeline-live.mjs` | transcript replay at call speed |
| `teams-contested-word-detector.mjs`, `teams-csrc-live-model.mjs` | duplicated-phrase detection for display |
| `safe-resource-url.mjs` | admits only http, https and blob resource URLs |

The TypeScript tools import the pipeline's source by relative path; run them with the `tsx` of the
`@vexa/mixed-pipeline` package, after `pnpm install`. In the commands below `$PRIVATE` is a directory
of your own, given as an absolute path, and the commands run from the repository root.

## Generate a result

```bash
EVAL_UI="$PWD/meetings/shared/checks/eval/mixed-ui"
VEXA_STT_TOKEN=<token> pnpm --filter @vexa/mixed-pipeline exec tsx "$EVAL_UI/teams-csrc-fixture-eval.ts" \
  --captured "$PRIVATE/fixture/captured-signal.jsonl" \
  --csrc "$PRIVATE/fixture/csrc.jsonl" \
  --wav "$PRIVATE/fixture/meeting.wav" \
  --out "$PRIVATE/output/result.json" \
  --slice-wav-out "$PRIVATE/output/audio.wav" \
  --cache-dir "$PRIVATE/cache" \
  --stt-url http://127.0.0.1:8085 \
  --start-sec 60 \
  --duration-sec 1200
```

The result holds the final rows and the ordered emission tape: draft, rewrite, clear, timeout
promotion and final confirmation events with their virtual emission times.

## View it

```bash
node meetings/shared/checks/eval/mixed-ui/server.mjs --root "$PRIVATE/output" --port 8769
```

- Diagnostic timeline: `http://127.0.0.1:8769/?data=/result.json&audio=/audio.wav`
- Transcript replay: `http://127.0.0.1:8769/live.html?data=/result.json&audio=/audio.wav`

The audio element is the replay clock. Seeking rebuilds the transcript through the same
draft/confirmed manager the clients use
([`meetings/clients/transcript-rendering`](../../../../clients/transcript-rendering), served from its `dist`);
playback releases only the events visible at that instant. The replay shows first-visible and
latest-update latency separately.

The server binds to `127.0.0.1`, serves files only from the absolute `--root`, rejects path escape, and
supports HTTP byte ranges so seeking works from any position.

## Replay on the wall clock

The emission tape is good for seeking, but its times are virtual. To measure delivery, replay the
capture on the wall clock into the pipeline:

```bash
pnpm --filter @vexa/mixed-pipeline exec tsx "$EVAL_UI/teams-csrc-live-replay-server.ts" \
  --captured "$PRIVATE/fixture/captured-signal.jsonl" \
  --csrc "$PRIVATE/fixture/csrc.jsonl" \
  --cache-dir "$PRIVATE/cache" \
  --start-sec 60 \
  --duration-sec 1200 \
  --cadence-ms 2000 \
  --port 8771 \
  --stt-url http://127.0.0.1:8085 \
  --stt-model large-v3-turbo
```

It serves `/events` (server-sent events), `/start`, `/status` and `/audio.wav`. `live.html?mode=pipeline`
reads that stream from the address in its `backend` parameter; the replay server sends no
cross-origin headers, so put both servers behind one origin to use the page.

`--stt-url` is optional. Without it, a cache miss stops the replay. With it, the replay sends the PCM
slice through the normal `TranscriptionClient`, writes the result into the cache and continues. Pass
`VEXA_STT_TOKEN` in the environment, never on the command line.

Cadence boundaries are replay events of their own, ordered after any PCM frame with the same
timestamp. Do not drive cadence from the next audio frame: captured PCM has gaps of several seconds,
so overdue requests would bunch up and earlier slices would include later audio.

## Contested phrases

When rows from two CSRCs hold the same phrase at the same time, both rows stay, and the viewer wraps
the phrase as `⟦words⟧{CSRC A↔CSRC B}`. It chooses no owner. See
[Contested words](../../../../bot/modules/mixed-pipeline/README.md#contested-words).

## Checks

The `*.test.mjs` files here run in the `@vexa/mixed-pipeline` test script:

```bash
pnpm --filter @vexa/mixed-pipeline test
```
