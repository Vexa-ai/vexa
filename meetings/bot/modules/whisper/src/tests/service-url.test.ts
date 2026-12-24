/**
 * The three ways an operator names an OpenAI-compatible endpoint reach the same URL, and word
 * timestamps are asked for unless the caller declines them. Stubs global fetch.
 * Run: npm test (chained)  or  npx tsx src/service-url.test.ts
 */
import { TranscriptionClient } from '../index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

async function send(config: { serviceUrl: string; wordTimestamps?: boolean }): Promise<{ url: string; body: string }> {
  const seen = { url: '', body: '' };
  const realFetch = globalThis.fetch;
  (globalThis as any).fetch = async (url: unknown, init: { body: Buffer }) => {
    seen.url = String(url);
    seen.body = Buffer.from(init.body).toString('latin1');
    return new Response(JSON.stringify({ text: 'ok', language: 'en', duration: 0.1, segments: [] }), { status: 200 });
  };
  try {
    await new TranscriptionClient(config).transcribe(new Float32Array(1600).fill(0.05), 'en');
  } finally {
    globalThis.fetch = realFetch;
  }
  return seen;
}

async function run() {
  const cases: Array<[string, string]> = [
    ['https://stt.test', 'https://stt.test/v1/audio/transcriptions'],
    ['https://stt.test/openai/v1', 'https://stt.test/openai/v1/audio/transcriptions'],
    ['https://stt.test/openai/v1/', 'https://stt.test/openai/v1/audio/transcriptions'],
    ['https://stt.test/v1/audio/transcriptions/', 'https://stt.test/v1/audio/transcriptions'],
    ['https://stt.test/apiv1', 'https://stt.test/apiv1/v1/audio/transcriptions'],
  ];
  for (const [serviceUrl, expected] of cases) {
    const { url } = await send({ serviceUrl });
    check(`${serviceUrl} → ${expected}`, url === expected, `got ${url}`);
  }
  check('word timestamps are asked for by default',
    (await send({ serviceUrl: 'https://stt.test' })).body.includes('timestamp_granularities'));
  check('wordTimestamps: false leaves the field out',
    !(await send({ serviceUrl: 'https://stt.test', wordTimestamps: false })).body.includes('timestamp_granularities'));

  if (failed) { console.error(`\n❌ service url: ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ service url: every accepted shape reaches one endpoint.');
}
run().catch((e) => { console.error(e); process.exit(1); });
