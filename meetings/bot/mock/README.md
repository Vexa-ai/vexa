# meetings/bot/mock — a stand-in bot for testing the backend

**Concern:** a contract-faithful stand-in for the real bot, so the **backend** can be tested on its own
on the real compose stack — no browser, no STT, no GPU, runnable anywhere. The bot's capture-quality
check against a live meeting (`meetings/bot/eval/`) is the other kind: this one is cheap and broad.

**How it stays faithful:** it reuses the bot's REAL `createOrchestrator` + the REAL adapters
(`lifecycle-http` · `transcript-redis` · `acts-redis` + a recording uploader); only the two heavy
ports are faked — `JoinDriver` → `fakeJoinDriver`, `Pipeline` → `fakePipeline` (`scenarios.ts`). The
backend therefore sees prod-identical lifecycle.v1 emission, and the mock **cannot** emit off-contract
— re-proven by `mock.test.ts` (every emission validated vs the sealed `lifecycle.v1`/`transcript.v1`).

**Surface:**
- `scenarios.ts` — the scenario registry + the two fake ports. Scenario via env `MOCK_SCENARIO`.
- `main.ts` — the mock composition root (real adapters + the fakes); the worker entrypoint baked into
  `mock-bot:dev` (swapped in via `BROWSER_IMAGE` for the `MOCK_BOT=1` `gate:compose` run).
- `install/` — the packages the image installs, locked by hash (`npm ci`).
- `mock.test.ts` — the fidelity test (offline; `npx tsx mock/tests/mock.test.ts`).

**Scenarios:** `normal · join-timeout · reject · crash · immediate-stop · continue · speak-ack ·
emit-n-segments · slow-join · recording · silence-left-alone` — one per backend behaviour (lifecycle FSM · join-retry ·
attributable failure · max-bots-adjacent · recording receiver · acts round-trip · leaving when alone).

**Depends on:** `../src/{config,orchestrator,join,adapters}` (the real bot, reused). It is
**not** a published library (no consumers import it) — it is a test/validation worker.
