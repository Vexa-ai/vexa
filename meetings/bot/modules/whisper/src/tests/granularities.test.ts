/**
 * Word timestamps reach every kind of backend: the plain field that a transcription service of any
 * release reads; the array of the OpenAI audio API, for a backend that checks the schema and answers
 * 400 to the plain name (Groq: "unknown param `timestamp_granularities`"); and none, for a backend
 * that knows neither. What a backend refuses is refused once per client. `segment` rides the array
 * beside `word` because such a backend answers `segments: null` to `word` alone, and the client
 * reads `data.segments`. Stubs global fetch and inspects the multipart body.
 * Run: npm test (chained)  or  npx tsx src/granularities.test.ts
 */
import { TranscriptionClient } from '../index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const PLAIN = 'timestamp_granularities';
const ARRAY = 'timestamp_granularities[]';
const realFetch = globalThis.fetch;
/** Replace global fetch with a backend that refuses the given fields, and keep every body it saw. */
function backend(refuses: string[]): string[] {
  const bodies: string[] = [];
  (globalThis as any).fetch = async (_url: unknown, init: { body: Buffer }) => {
    const body = Buffer.from(init.body).toString('latin1');
    bodies.push(body);
    const bad = refuses.find((name) => partValues(body, name).length > 0);
    if (bad) return new Response(JSON.stringify({ error: { message: `unknown param \`${bad}\`` } }), { status: 400 });
    return new Response(JSON.stringify({ text: 'ok', language: 'en', duration: 0.1,
      segments: [{ start: 0, end: 0.1, text: 'ok' }] }), { status: 200 });
  };
  return bodies;
}
/** Every value sent under the given form-part name, in wire order. */
function partValues(body: string, name: string): string[] {
  const escaped = name.replace(/[[\]]/g, '\\$&');
  return [...body.matchAll(new RegExp(`name="${escaped}"\\r\\n\\r\\n([^\\r]*)\\r\\n`, 'g'))].map((m) => m[1]);
}

/** The spelling each request used, in wire order. */
const spellings = (bodies: string[]) => bodies.map((b) =>
  partValues(b, ARRAY).length ? 'array' : partValues(b, PLAIN).length ? 'plain' : 'none');

async function run() {
  const pcm = new Float32Array(1600).fill(0.05); // 0.1s of audio
  const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

  {
    const bodies = backend([]);
    const client = new TranscriptionClient({ serviceUrl: 'http://stt.test' });
    await client.transcribe(pcm, 'en');
    check('a backend that takes the plain field is asked as always',
      same(spellings(bodies), ['plain']) && same(partValues(bodies[0], PLAIN), ['word']), spellings(bodies).join());
  }
  {
    const bodies = backend([PLAIN]);
    const client = new TranscriptionClient({ serviceUrl: 'http://stt.test', maxRetries: 0 });
    const first = await client.transcribe(pcm, 'en');
    await client.transcribe(pcm, 'en');
    check('a schema-checking backend gets the array, and later requests start with it',
      same(spellings(bodies), ['plain', 'array', 'array']), spellings(bodies).join());
    check('segment is requested alongside word',
      same(partValues(bodies[1], ARRAY), ['segment', 'word']), JSON.stringify(partValues(bodies[1], ARRAY)));
    check('verbose_json still accompanies the granularities',
      partValues(bodies[1], 'response_format')[0] === 'verbose_json');
    check('the refused request still answers, with its segments', first.segments.length === 1 && first.text === 'ok');
  }
  {
    const bodies = backend([PLAIN]);
    const client = new TranscriptionClient({ serviceUrl: 'http://stt.test', maxRetries: 0 });
    await Promise.all([client.transcribe(pcm, 'en'), client.transcribe(pcm, 'en')]);
    check('requests refused together settle on the array',
      same(spellings(bodies).sort(), ['array', 'array', 'plain', 'plain']), spellings(bodies).join());
  }
  {
    const bodies = backend([PLAIN, ARRAY]);
    const client = new TranscriptionClient({ serviceUrl: 'http://stt.test', maxRetries: 0 });
    const r = await client.transcribe(pcm, 'en');
    check('a backend that knows neither is not asked',
      same(spellings(bodies), ['plain', 'array', 'none']) && r.text === 'ok', spellings(bodies).join());
  }

  globalThis.fetch = realFetch;
  console.log(failed === 0 ? '\n✅ granularities: all checks passed' : `\n❌ granularities: ${failed} check(s) failed`);
  process.exit(failed === 0 ? 0 : 1);
}

run().catch((e) => { console.error(e); process.exit(1); });
