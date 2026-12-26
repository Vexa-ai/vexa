# bot/scripts

[`bot-hot.ts`](bot-hot.ts) (`pnpm --filter @vexa/bot bot-hot`) — publish hot bot code and choose what
each share of launches runs: [`bot-hot.v1`](../../shared/contracts/bot-hot.v1/README.md).

[`check-isolation.js`](check-isolation.js) — the service's `gate:isolation` check: every import in `src/` and
`side_processes/` is inside this package, a Node builtin, or a dependency `package.json` declares. Run as
`node scripts/check-isolation.js`.

[`run-tests.mjs`](run-tests.mjs) — `npm test`: finds and runs every `*.test.*` under the folders it is given.

[`test-clock.mjs`](test-clock.mjs) — the clock of a test that waits. Imported first, it makes one turn of the
event loop one millisecond, so the result does not depend on how busy the machine is. A test that waits for a
child process, a browser or the disk keeps real time; [its test](tests/test-clock.test.mjs) refuses one that does both.
