# meetings/shared/checks/eval/src

Deployment-agnostic, zero-npm-dep (ESM + Python, global `fetch`):
- [`speakers.mjs`](speakers.mjs) — the 9-voice roster + API helpers (`activeKeys` polls `GET /bots`).
- [`launch.mjs`](launch.mjs) — `POST /bots` per test account, staggered; waits for admission.
- [`drive.mjs`](drive.mjs) — the rotation/overlap engine: `POST …/speak` cached TTS on a master clock → `truth.jsonl`.
- [`corpus.mjs`](corpus.mjs) — (re)builds the TTS clip pools (Deepgram Aura); cached in `cache/`.
- [`segment_bus.py`](segment_bus.py) — publishes fixture segments onto `transcription_segments` signed for their meeting, as a bot does, and reads back the collector's `tc:meeting:{meeting_id}` (`counting_matrix.py`).
- [`judge.py`](judge.py) — reads `GET /transcripts/{platform}/{native}` and scores vs truth → the 3 metrics.
- [`replay.mjs`](replay.mjs) — re-send an older tape OR a `captured-signal.v1` (auto-detected; re-encoded to the `@vexa/capture-codec` wire) into a live desktop ingest.
- [`analyze.mjs`](analyze.mjs) — score a transcript; `--flag-issues` emits `flagged-issue.v1` records from its mis-attribution / over-segmentation checks.
- [`flag-store.mjs`](flag-store.mjs) — the flag store + system queue + `routeToReplay` (flag→store→surface→replay-routing).
- [`observe.mjs`](observe.mjs) — watches a live session's transcript on the desktop `/ws` and prints how it forms and churns.
- [`capture.mjs`](capture.mjs) — checks a tape's raw signal: did audio arrive, is it near-silent, does it stall.
- [`benchmark.mjs`](benchmark.mjs) — re-transcribes a tape's full audio offline and diffs it against the live transcript, to find dropped turns.
- [`noise.mjs`](noise.mjs) — makes one bot emit brief noise bursts, so the active-speaker flicker can be reproduced.
- [`distill.mjs`](distill.mjs) — cuts a recorded `captured-signal.v1` session down to a small replay fixture.
- [`counting_fixture.py`](counting_fixture.py) — builds a deterministic 1..N counting fixture offline.
- [`counting_matrix.py`](counting_matrix.py) — pushes each counting scenario through the collector and checks the 1..N and speakers survive.
- [`read-redis-transcript.mjs`](read-redis-transcript.mjs) — turns a `transcription_segments` stream dump into the shape `analyze.mjs` scores.

The offline checks that use ajv (hoisted at the repo root) live elsewhere: the flag check
`../flag.test.mjs`, and the replay check `meetings/bot/src/transcription/tests/replay.test.ts` (`gate:replay`).
