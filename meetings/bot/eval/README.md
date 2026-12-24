# @vexa/bot — eval

Runs the bot image as a standalone container against a live Google Meet, with synthetic speakers, a
live viewer and a PASS/FAIL verdict. It reuses the shared [`meetings/shared/checks/eval`](../../shared/checks/eval) harness and
adds the runner, the viewer and the verdict. Two more tools here need no meeting: they measure the
transcription lanes and the STT filters against a real STT service.

| File | What it does |
|---|---|
| `run.sh` | the whole run: viewer → bot → feed → speakers → score → verdict |
| `viewer/` | a page with the transcript, the lifecycle and the verdict, fed over HTTP |
| `feed.mjs` | copies the bot's lifecycle log and its transcript stream to the viewer |
| `verdict.mjs` | scores with `analyze.mjs` and `judge.py` against [`BASELINE.md`](../../shared/checks/eval/BASELINE.md); exits 0 or 1 |
| `attribute.mjs` | on a failure, names the package the failing metric points at |
| `verify.sh` | offline self-test of the verdict: a clean fixture passes, a mislabelled one fails |
| `guarantee.ts` | replays a synthetic multi-speaker fixture through a platform's real lane, with an injected STT fault; reports right words and right words under the right name in percent of the words said, and latency |
| `confidence.ts` | records what an STT returns per segment and scores candidate confidence rules on it |
| `config.env.example` | settings of a run; copy to `config.env` (ignored by git) |

## Run it against a meeting

You need:

- a Docker host you reach over ssh (`BOT_HOST` in `config.env`), running the compose stack and holding the
  bot image (`BOT_IMAGE`). `VEXA_NET`, `REDIS_CONTAINER` and `RUNTIME_CONTAINER` name the stack's
  network and containers;
- a settings file for the speakers (`SECRETS`, by default `meetings/shared/checks/eval/secrets.env`), as in
  [`secrets.env.example`](../../shared/checks/eval/secrets.env.example), with the tokens of the accounts that own the
  speaker bots, and the generated clips. Never commit or print the tokens. Without the file the run
  skips the speakers: talk in the meeting yourself, and read the result as a smoke test.

```bash
cp meetings/bot/eval/config.env.example meetings/bot/eval/config.env
make -C meetings/bot/eval run MEETING=<meeting-id>
```

The run prints one marker per phase:

1. `EYEBALL: http://localhost:8090` — open the viewer (`VIEWER_PORT`).
2. `ADMIT: …` — a person lets the bot, and on a first run the speakers, in from the lobby.
3. `[run] bot is ACTIVE` — the speakers start.
4. `VERDICT PASS` or `VERDICT FAIL`, with the metrics.

The bot gets no callback URL, so its lifecycle comes from its log. The transcript is read from the
`transcription_segments` stream. Results are written to `/tmp/bot-eval-<meeting-id>.*`.

## The verdict

- **Must be zero:** wrong names, duplicates, unbound speakers, leakage, and hijacks in a noise run.
- **At most 10%:** segments cut mid-sentence.
- **Reported only:** completeness and attribution percentage; delays in `/speak` shift the truth timeline
  and distort attribution.
- No segments at all is a failure.

A PASS covers what the metrics measure. It says nothing about recording upload, or about words lost in
transcription beyond the completeness figure.

## When it fails

| Symptom | Look at |
|---|---|
| never `active` | `@vexa/join`, `@vexa/remote-browser` |
| `active`, no audio | the capture bridge, `@vexa/gmeet-capture` |
| audio, no text | `@vexa/transcribe-whisper` |
| wrong names, unbound speakers, cuts, hijacks | `@vexa/gmeet-pipeline` |

Reproduce it offline through the real pipeline with `pnpm --filter @vexa/bot run replay`.

## Without a meeting

```bash
make -C meetings/bot/eval verify     # the verdict's self-test
make -C meetings/bot/eval viewer     # the viewer alone

cd meetings/bot
STT_URL=<url> STT_TOKEN=<token> npx tsx eval/guarantee.ts --fixture <dir> --platform google_meet --fault none
STT_URL=<url> STT_TOKEN=<token> npx tsx eval/confidence.ts --set <name> --out rows.jsonl --nonspeech
```

The header of each script lists its options and its fixture format. Use synthetic voices, and keep any
output that holds text out of the repository.
