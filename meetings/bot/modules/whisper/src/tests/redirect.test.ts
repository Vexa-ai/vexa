/**
 * A service that answers 307 or 308 still gets the audio: the same bytes and headers arrive at the second
 * address of the same service, and neither the audio nor the key ever reaches another one.
 *
 *   tsx src/tests/redirect.test.ts
 */
import { createServer, type IncomingHttpHeaders, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { TranscriptionClient } from '../transcription-client.js';
import { postAudio } from '../post-audio.js';
import { setLogger } from '../log.js';

setLogger(() => {});
let failed = 0;
const check = (name: string, ok: boolean, detail = '') => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok || !detail ? '' : ` — ${detail}`}`);
  if (!ok) failed++;
};

interface Got { method?: string; url?: string; headers: IncomingHttpHeaders; body: Buffer }
const PATH = '/v1/audio/transcriptions';
const listen = async (answer: (got: Got) => { status: number; location?: string }): Promise<{ server: Server; port: number; got: Got[] }> => {
  const got: Got[] = [];
  const server = createServer((req, res) => {
    const parts: Buffer[] = [];
    req.on('data', (part: Buffer) => parts.push(part));
    req.on('end', () => {
      const one = { method: req.method, url: req.url, headers: req.headers, body: Buffer.concat(parts) };
      got.push(one);
      const { status, location } = answer(one);
      res.writeHead(status, { 'content-type': 'application/json', ...(location ? { location } : {}) });
      res.end(status === 200 ? '{"text":"heard","language":"en","duration":1}' : '');
    });
  });
  await new Promise<void>((done) => server.listen(0, '127.0.0.1', done));
  return { server, port: (server.address() as AddressInfo).port, got };
};
const audio = Float32Array.from({ length: 16000 * 6 }, (_, i) => Math.sin(i / 7) * 0.4);
const client = (port: number) => new TranscriptionClient({
  serviceUrl: `http://127.0.0.1:${port}`, apiToken: 'test-token', maxRetries: 0, retryDelayMs: 1 });
const outcome = (port: number) => client(port).transcribe(audio, 'en').then((r) => r.text, (e) => `${e.kind} ${e.status}`);

console.log(`redirects on Node ${process.version}`);

for (const status of [307, 308]) {
  const service = await listen(({ url }) => url === PATH ? { status, location: '/second' } : { status: 200 });
  const text = await outcome(service.port);
  const [first, second] = service.got;
  check(`${status}: the audio is transcribed`, text === 'heard', text);
  check(`${status}: the second address gets one POST`, service.got.length === 2 && second?.method === 'POST' && second.url === '/second');
  check(`${status}: with the same bytes`, !!second && second.body.length > 10_000 && second.body.equals(first.body));
  check(`${status}: and the same headers`, JSON.stringify(second?.headers) === JSON.stringify(first.headers)
    && second?.headers.authorization === 'Bearer test-token' && !!second.headers['idempotency-key'], JSON.stringify(second?.headers));
  service.server.close();
}

for (const status of [307, 308]) {
  const other = await listen(() => ({ status: 200 }));
  for (const [where, host] of [['another host', 'localhost'], ['another port', '127.0.0.1']]) {
    const service = await listen(() => ({ status, location: `http://${host}:${other.port}/second` }));
    const text = await outcome(service.port);
    check(`${status} to ${where}: nothing is sent there, and the caller is told`, other.got.length === 0 && text === `unknown ${status}`, text);
    service.server.close();
  }
  other.server.close();
}

{
  const service = await listen(({ url }) => url === PATH ? { status: 302, location: '/page' } : { status: 200 });
  const text = await outcome(service.port);
  check('302: not repeated without the audio, and the caller is told', service.got.length === 1 && text === 'unknown 302', text);
  service.server.close();
}
{
  const service = await listen(() => ({ status: 307, location: PATH }));
  const text = await outcome(service.port);
  check('a loop ends', service.got.length === 21 && text === 'unknown 307', `${service.got.length} ${text}`);
  service.server.close();
}
{
  const service = await listen(() => ({ status: 200 }));
  const text = await outcome(service.port);
  check('without a redirect: one request, transcribed', service.got.length === 1 && text === 'heard', text);
  service.server.close();
}
{
  // http to https on the same host: the audio goes on, the key does not
  const real = globalThis.fetch;
  const sent: { url: string; headers: Record<string, string>; bytes: number }[] = [];
  globalThis.fetch = (async (url: string, init: { headers: Record<string, string>; body: Buffer }) => {
    sent.push({ url, headers: init.headers, bytes: init.body.length });
    return sent.length === 1 ? new Response(null, { status: 308, headers: { location: 'https://stt.example.test/x' } }) : new Response('{}');
  }) as unknown as typeof fetch;
  await postAudio('http://stt.example.test/x', { headers: { Authorization: 'Bearer test-token', 'Idempotency-Key': 'k' }, body: Buffer.alloc(9), signal: AbortSignal.timeout(1000) });
  globalThis.fetch = real;
  check('http to https: the audio is repeated without the key', sent.length === 2 && sent[1].url === 'https://stt.example.test/x'
    && sent[1].bytes === 9 && !('Authorization' in sent[1].headers) && sent[1].headers['Idempotency-Key'] === 'k', JSON.stringify(sent));
}

if (failed) { console.error(`\n❌ redirect: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ redirect: a redirected request keeps its audio, inside the service only');
process.exit(0);
