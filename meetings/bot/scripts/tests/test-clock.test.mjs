// A test on the test clock must do its work in its own process: a browser's or a child's takes no turns of the
// clock, so a wait is over before they have answered, and "it never happened" is always true.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const MEETINGS = fileURLToPath(new URL('../../../', import.meta.url));
const ON_THE_CLOCK = /^import ['"][^'"]*\/test-clock\.mjs['"];/m;
const ANOTHER_PROCESS = /\blaunch(PersistentBrowser|PersistentContext|WithSandbox)\s*\(|\bchromium\b.*\blaunch\b|from '(node:)?(child_process|worker_threads)'/;
const wrong = (source) => ON_THE_CLOCK.test(source) && ANOTHER_PROCESS.test(source);

test('no test on the test clock starts a browser or another process', () => {
  const files = ['bot', 'desktop'].flatMap((part) => readdirSync(join(MEETINGS, part), { recursive: true })
    .filter((file) => /\.test\.(ts|mjs)$/.test(file) && !/(^|\/)(node_modules|dist)\//.test(file)).map((file) => join(part, file)));
  const sources = files.map((file) => [file, readFileSync(join(MEETINGS, file), 'utf8')]);
  assert.ok(sources.filter(([, source]) => ON_THE_CLOCK.test(source)).length > 50, 'the tests on the clock were not found');
  assert.deepEqual(sources.filter(([, source]) => wrong(source)).map(([file]) => file), []);
});

test('it sees one that does', () => {
  const clock = "import '../../../scripts/test-clock.mjs';\n";
  assert.ok(wrong(`${clock}import { spawn } from 'node:child_process';`));
  assert.ok(wrong(`${clock}({ context } = await launchPersistentBrowser({ dataDir }));`));
  assert.ok(!wrong(`${clock}setTimeout(done, 30);`));
  assert.ok(!wrong("await launchPersistentBrowser({ dataDir });"));
});
