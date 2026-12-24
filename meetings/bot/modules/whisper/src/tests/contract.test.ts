/**
 * The client against the transcription.v1 goldens: it sends exactly the `Request` examples, reads
 * every field of the `Answer` examples, and turns the `Error` examples into its faults or a step down.
 *   npx tsx src/contract.test.ts
 */
import { isDeepStrictEqual } from 'node:util';
import { readFileSync } from 'node:fs';
import { SttGate, TranscriptionClient, TranscriptionError, type TranscriptionClientConfig } from '../index.js';
import { setLogger } from '../log.js';

setLogger(() => {});
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const same = (name: string, got: unknown, want: unknown) =>
  check(name, isDeepStrictEqual(got, want), `got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);

const golden = (name: string) =>
  JSON.parse(readFileSync(new URL(`../../../../../shared/contracts/transcription.v1/golden/${name}.json`, import.meta.url), 'utf8'));

/** The multipart request on the wire, in the shape of the contract's `Request`. */
function wireRequest(headers: Record<string, string>, body: Buffer): unknown {
  const boundary = headers['Content-Type'].match(/^multipart\/form-data; boundary=(.+)$/)![1];
  const fields: Record<string, string> = {};
  let file: unknown;
  for (const part of body.toString('latin1').split(`--${boundary}`).slice(1, -1)) {
    const end = part.indexOf('\r\n\r\n');
    const head = part.slice(0, end);
    const name = head.match(/ name="([^"]+)"/)![1];
    const filename = head.match(/filename="([^"]+)"/)?.[1];
    if (filename) file = { filename, content_type: head.match(/Content-Type: (.+)$/)![1] };
    else fields[name] = Buffer.from(part.slice(end + 4, -2), 'latin1').toString('utf8');
  }
  return { ...(headers.Authorization ? { authorization: headers.Authorization } : {}), file, fields };
}

/** Replace global fetch with a backend that gives `answers` in turn; returns the requests it saw. */
function backend(...answers: Response[]): unknown[] {
  const seen: unknown[] = [];
  (globalThis as any).fetch = async (url: string, init: { headers: Record<string, string>; body: Buffer }) => {
    if (!url.endsWith('/v1/audio/transcriptions')) throw new Error(`unexpected url ${url}`);
    seen.push(wireRequest(init.headers, init.body));
    return answers.shift()!;
  };
  return seen;
}
const ok = (name: string) => Response.json(golden(name));
const refusal = (name: string, change: { status?: number; body?: unknown } = {}) => {
  const e = { ...golden(name), ...change };
  return Response.json(e.body, { status: e.status, headers: e.retry_after ? { 'retry-after': e.retry_after } : {} });
};
const client = (config: Partial<TranscriptionClientConfig> = {}) =>
  new TranscriptionClient({ serviceUrl: 'http://stt.test', maxRetries: 0, ...config });
async function faultOf(call: Promise<unknown>): Promise<TranscriptionError | null> {
  try { await call; return null; } catch (e) { return e instanceof TranscriptionError ? e : null; }
}

const realFetch = globalThis.fetch;
const pcm = new Float32Array(5 * 16000).fill(0.05);   // audible for the whole of the golden's segments

// ── the request ───────────────────────────────────────────────────────────────────────────────────
{
  const seen = backend(ok('Answer.empty'));
  await client().transcribe(pcm);
  same('an unconfigured client sends Request.minimal', seen, [golden('Request.minimal')]);
}
{
  const seen = backend(ok('Answer.empty'));
  await client({ apiToken: 'example-token', model: 'large-v3-turbo', maxSpeechDurationSec: 15, minSilenceDurationMs: 100 })
    .transcribe(pcm, 'en', 'We agreed on the budget.');
  same('a fully configured client sends Request.full', seen, [golden('Request.full')]);
}

// ── the answer ────────────────────────────────────────────────────────────────────────────────────
for (const name of ['Answer.segments', 'Answer.empty']) {
  backend(ok(name));
  same(`every field of ${name} is read`, await client().transcribe(pcm), golden(name));
}
{
  const { text } = golden('Answer.text-only');
  const missing = { text, language_probability: 0, duration: 0, segments: [] };
  const seen = backend(ok('Answer.text-only'), ok('Answer.text-only'));
  const c = client();
  same('Answer.text-only answers verbose_json: the missing fields read as unknown, 0 and none',
    await c.transcribe(pcm), { ...missing, language: 'unknown' });
  same('Answer.text-only: a missing language reads as the one asked for', await c.transcribe(pcm, 'en'), { ...missing, language: 'en' });
  same('Answer.text-only is no refusal: verbose_json is asked for again', (seen[1] as any).fields.response_format, 'verbose_json');
}

// ── stepping down ─────────────────────────────────────────────────────────────────────────────────
{
  const seen = backend(refusal('Error.verbose-json-refused'), refusal('Error.flac-refused'), ok('Answer.text-only'), ok('Answer.text-only'));
  const c = client();
  await c.transcribe(pcm);
  await c.transcribe(pcm);
  same('Error.verbose-json-refused, then Error.flac-refused → Request.fallback, for this and later requests',
    seen.slice(2), [golden('Request.fallback'), golden('Request.fallback')]);
}
/** What the second request asks for after one refusal, or null when the client gave up. */
async function afterRefusal(error: Response): Promise<string | null> {
  const seen: any[] = backend(error, ok('Answer.empty'));
  await faultOf(client().transcribe(pcm));
  return seen[1] ? `${seen[1].file.filename} ${seen[1].fields.response_format}` : null;
}
for (const [status, json, wav] of [
  [400, 'audio.flac json', 'audio.wav verbose_json'], [404, 'audio.flac json', 'audio.wav verbose_json'],
  [415, 'audio.flac json', 'audio.wav verbose_json'], [422, 'audio.flac json', 'audio.wav verbose_json'],
  [401, null, null], [402, null, null], [403, null, null], [429, null, null],
] as const) {
  same(`${status} ${json ? 'steps down' : 'does not step down'}`, [
    await afterRefusal(refusal('Error.verbose-json-refused', { status })),
    await afterRefusal(refusal('Error.flac-refused', { status })),
  ], [json, wav]);
}
for (const words of ['FLAC', 'format', 'decode', 'unsupported', 'invalid audio', 'invalid file']) {
  same(`a refusal saying "${words}" switches to WAV`, await afterRefusal(refusal('Error.flac-refused', { body: { detail: words } })), 'audio.wav verbose_json');
}
same('a 4xx saying none of these is given up', await afterRefusal(refusal('Error.flac-refused', { body: { detail: 'no such model' } })), null);

// ── the errors ────────────────────────────────────────────────────────────────────────────────────
{
  backend(refusal('Error.busy'));
  const f = await faultOf(client().transcribe(pcm));
  same('Error.busy → an overload with its Retry-After', [f?.kind, f?.status, f?.overloaded, f?.retryAfterMs], ['unavailable', 503, true, 1000]);
}
for (const said of ['429', 'saturated', 'rate limit', 'too many requests', 'overloaded', 'at capacity']) {
  backend(refusal('Error.busy', { status: 500, body: { detail: said } }));
  const f = await faultOf(client().transcribe(pcm));
  same(`a 500 saying "${said}" → an overload with its Retry-After`, [f?.overloaded, f?.retryAfterMs], [true, 1000]);
}
{
  backend(refusal('Error.busy', { status: 500, body: { detail: 'internal error' } }));
  const f = await faultOf(client().transcribe(pcm));
  same('any other 500 → retried, its Retry-After not read', [f?.retryable, f?.overloaded, f?.retryAfterMs], [true, false, undefined]);
}
same('a Retry-After is honoured up to 120 s', new SttGate().onOverload(600_000), 120_000);
{
  backend(refusal('Error.unauthorized'));
  const f = await faultOf(client().transcribe(pcm));
  same('Error.unauthorized → unauthorized, not retried', [f?.kind, f?.status, f?.retryable], ['unauthorized', 401, false]);
}

globalThis.fetch = realFetch;
if (failed) { console.error(`\n❌ contract: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('✅ contract: the client sends and reads the transcription.v1 goldens');
