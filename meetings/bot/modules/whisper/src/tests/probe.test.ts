/**
 * After repeated overload answers one probe goes out alone and every other request waits for it. So
 * however the probe ends, the gate must hear of it: a probe it is still waiting for holds the speech of
 * the rest of the meeting. Each case opens the breaker, ends the probe one way, and expects every
 * request to end, and at least the stated number of the four to be heard.
 *
 *   npx tsx src/tests/probe.test.ts
 */
import '../../../../scripts/test-clock.mjs';
import { createServer, type ServerResponse } from 'node:http';
import { SttGate, TranscriptionClient } from '../index.js';
import { setLogger } from '../log.js';

const lines: string[] = [];
setLogger((line) => { lines.push(line); });
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

/** Ends one request its own way, or returns false to let it be served. */
type End = (form: string, res: ServerResponse) => boolean;
let end: End = () => false;
const server = createServer((req, res) => {
  const chunks: Buffer[] = [];
  req.on('data', (c) => chunks.push(c));
  req.on('end', () => {
    if (end(Buffer.concat(chunks).toString('latin1'), res)) return;
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ text: 'heard', language: 'en', duration: 1, segments: [] }));
  });
});
await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
const serviceUrl = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
const pcm = new Float32Array(1600).fill(0.05);

const answer = (code: number, body = 'no', headers = {}) => (res: ServerResponse) => { res.writeHead(code, headers); res.end(body); };
/** Only the first request after the breaker opened ends this way. */
const once = (how: (res: ServerResponse) => void): End => {
  let done = false;
  return (_form, res) => { if (done) return false; done = true; how(res); return true; };
};
/** Every request that carries `field` is refused, as by a service that does not know it. */
const unknown = (field: RegExp, detail: string): End => (form, res) => { if (!field.test(form)) return false; answer(400, detail)(res); return true; };

/** Opens the breaker with three overload answers, then sends four windows; the first of them is the probe. */
async function probeEnds(name: string, how: End, heard: number, config = {}, refusedForm = false) {
  const gate = new SttGate({ backoffBaseMs: 20, backoffMaxMs: 20 });
  const client = new TranscriptionClient({ serviceUrl, gate, maxRetries: 0, requestTimeoutMs: 150, minRequestTimeoutMs: 150, ...config });
  end = (_form, res) => { answer(429, 'busy')(res); return true; };
  for (let i = 0; i < 3; i++) await client.transcribe(pcm).catch(() => {});
  const opened = gate.stats().breakerOpen;

  let sent = 0;
  lines.length = 0;
  end = (form, res) => { sent++; return how(form, res); };
  const windows = Promise.all([1, 2, 3, 4].map(() => client.transcribe(pcm).then((r) => r.text, (e) => e.kind as string)));
  const answers = await Promise.race([windows, new Promise<string[]>((r) => setTimeout(() => r([]), 3000))]);
  const { breakerOpen, queued, inFlight } = gate.stats();
  // Every window went out, and a refused form at least once more.
  const allSent = sent >= (refusedForm ? 5 : 4);
  const said = lines.some((line) => line.includes('[STT-PROBE]')) === refusedForm;
  check(name, allSent && said && opened && answers.filter((a) => a === 'heard').length >= heard && !breakerOpen && !queued && !inFlight,
    answers.length ? JSON.stringify({ answers, ...gate.stats() }) : `requests still wait after 3 s: ${JSON.stringify(gate.stats())}`);
}

const noTimes = unknown(/name="timestamp_granularities/, 'unknown field timestamp_granularities');
const noVerbose = unknown(/verbose_json/, 'verbose_json is not supported');
const noFlac = unknown(/audio\/flac/, 'cannot decode flac');

console.log('a probe refused for how it is written goes again in the next form:');
await probeEnds('timestamp_granularities, then its array', noTimes, 4, { wordTimestamps: true }, true);
await probeEnds('verbose_json', noVerbose, 1, {}, true);
await probeEnds('FLAC', noFlac, 4, { audioFormat: 'flac' }, true);
await probeEnds('all three, one after another', (f, res) => noTimes(f, res) || noVerbose(f, res) || noFlac(f, res), 1, { wordTimestamps: true, audioFormat: 'flac' }, true);

console.log('every other end of a probe frees the requests behind it:');
await probeEnds('an answer', () => false, 4);
await probeEnds('401', once(answer(401)), 3);
await probeEnds('402', once(answer(402)), 3);
await probeEnds('404', once(answer(404)), 3);
await probeEnds('a 400 that is not about the form', once(answer(400)), 3);
await probeEnds('500', once(answer(500)), 3);
await probeEnds('overloaded again', once(answer(503, 'busy')), 3);
await probeEnds('a redirect to another place', once(answer(302, '', { location: 'http://127.0.0.1:1/' })), 3);
await probeEnds('an answer that is not JSON', once(answer(200, '<html>')), 3);
await probeEnds('no answer in time', once(() => {}), 3);
await probeEnds('headers, then nothing', once((res) => { res.writeHead(200); res.write('{'); }), 3);
await probeEnds('a connection closed without an answer', once((res) => { res.destroy(); }), 3);

server.closeAllConnections();
server.close();
console.log(failed ? `\n❌ probe: ${failed} failed` : '\n✅ probe: every end of a probe reaches the gate');
process.exit(failed ? 1 : 0);
