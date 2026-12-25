/**
 * A request that ends in an overload answer pauses the request held behind it: releasing its slot lets nothing
 * out before the pause takes hold.
 *
 *   npx tsx src/tests/release-in-overload.test.ts
 */
import '../../../../scripts/test-clock.mjs';
import { createServer } from 'node:http';
import { TranscriptionClient, SttGate } from '../index.js';
import { setLogger } from '../log.js';

setLogger(() => {});
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const sentAt: number[] = [];
const server = createServer((req, res) => {
  req.resume();
  req.on('end', () => {
    sentAt.push(Date.now());
    if (sentAt.length === 1) { res.writeHead(429, { 'retry-after': '1' }); res.end('slow down'); return; }
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ text: 'ok', language: 'en', duration: 1, segments: [] }));
  });
});
await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
const url = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
const pcm = new Float32Array(1600).fill(0.05);

// One slot: the second window waits behind the first, which the service answers with 429 and Retry-After: 1.
const gate = new SttGate({ maxConcurrent: 1 });
const c = new TranscriptionClient({ serviceUrl: url, maxRetries: 3, retryDelayMs: 1, gate });
const texts = await Promise.all([c.transcribe(pcm), c.transcribe(pcm)].map((p) => p.then((r) => r.text)));
server.close();

const gap = sentAt[1] - sentAt[0];
check('the request held behind an overload answer waits out its Retry-After', gap >= 950, `second request ${gap}ms after the first`);
check('both windows are transcribed after the pause', texts.every((t) => t === 'ok'), JSON.stringify(texts));
if (failed) { console.error(`\n❌ release in overload: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ release in overload: nothing more goes out before the pause holds');
