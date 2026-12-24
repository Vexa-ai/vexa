# bot/scripts

[`bot-hot.ts`](bot-hot.ts) (`pnpm --filter @vexa/bot bot-hot`) — publish hot bot code and choose what
each share of launches runs: [`bot-hot.v1`](../../shared/contracts/bot-hot.v1/README.md).

[`check-isolation.js`](check-isolation.js) — the service's `gate:isolation` (P2) check: every
`src/` import must be intra-package, a Node builtin, or a declared dep (the composed bricks
`@vexa/{join, remote-browser, recording, record-chunker, gmeet-pipeline, mixed-pipeline,
transcribe-whisper}` + `ajv` / `ajv-formats` + devDeps) — never another brick's internals,
never another domain.

The orchestrator core (`config.ts · ports.ts · orchestrator.ts · contracts.ts`) imports only
its own files + node builtins + ajv; the `@vexa/*` front doors are touched solely at the
composition root (`index.ts`). Run by the gate as `node scripts/check-isolation.js`.

[`test-clock.mjs`](test-clock.mjs) — the clock of a test that waits. Imported first, it makes one turn of the
event loop one millisecond, so the result does not depend on how busy the machine is. A test that waits for a
child process, a browser or the disk keeps real time; [its test](tests/test-clock.test.mjs) refuses one that does both.
