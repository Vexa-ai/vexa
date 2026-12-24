/**
 * The chunks the page hands over and the ones the bot takes: the shipped startRecording and the shipped
 * sink over a stub page, with an uploader that only notes what it was given.
 *
 * Run: npx tsx src/capture/tests/recording-tap.test.ts
 */
import { startRecording } from '../recording-tap.js';
import { createBotRecordingSink } from '../../recording/chunk-sink.js';
import type { Invocation } from '../../config/index.js';

const g = globalThis as any;
let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const settled = (): Promise<void> => new Promise((r) => setTimeout(r, 0));

const inv: Invocation = {
  platform: 'google_meet', meetingUrl: 'https://meet.google.com/abc-defg-hij', botName: 'Vexa',
  redisUrl: 'redis://localhost:6379', recordingEnabled: true, connectionId: 'conn-tap',
};
const sent: { seq: number; parts?: number[] }[] = [];
const lines: string[] = [];
const sink = createBotRecordingSink({
  inv, log: (m) => lines.push(m),
  uploadChunk: (seq, _final, _format, _bytes, _at, continuity) => {
    sent.push({ seq, parts: continuity?.parts?.map((p) => p.chunk_seq) });
  },
});

/** The page's recorder, as the capture script creates it: `onChunk` is the bot's own. */
let recorder: { onChunk: (chunk: Record<string, unknown>) => Promise<boolean> } | undefined;
g.VexaBrowserUtils = {
  createRecordingTap: (opts: NonNullable<typeof recorder>) => {
    recorder = opts;
    return { async start() { /* */ }, async stop() { /* */ } };
  },
};
const page: any = {
  exposeFunction: async (name: string, fn: unknown) => { g[name] = fn; },
  evaluate: async (fn: (arg: unknown) => unknown, arg: unknown) => fn(arg),
};
await startRecording(page, inv, sink);

const HEADER = [0x1a, 0x45, 0xdf, 0xa3, 7];
const MORE = [0x1f, 0x43, 8];
const T = 1_791_460_000_000;
const part = (firstSeq: number) => ({ firstSeq, startedAtMs: T + 40_000, stoppedAtMs: T + 30_000, reason: 'recorder_error' });
const base64 = (bytes: number[]): string => Buffer.from(bytes).toString('base64');
const record = async (chunkSeq: number, bytes: number[], firstSeq?: number): Promise<void> => {
  await recorder!.onChunk({
    base64: base64(bytes), chunkSeq, isFinal: false, mimeType: 'audio/webm',
    ...(firstSeq === undefined ? {} : { part: part(firstSeq) }),
  });
  await settled();
};
const taken = (): string => sent.map((s) => s.seq).join(',');

await record(0, HEADER);
await record(1, MORE);
check("the recorder's chunks are taken", taken() === '0,1', taken());

g.__vexaRecordingChunk('', base64(HEADER), 2, false, 'audio/webm', T, { part: part(2) });
await settled();
check("a chunk without the recorder's key is not taken", taken() === '0,1', taken());

await record(2, MORE, 2);
check('a chunk that opens a part without a WebM header is not taken, and the log says so',
  taken() === '0,1' && lines.some((l) => l.includes('does not start a new part')), `${taken()} ${lines}`);
for (const firstSeq of [1, 3, Number.NaN]) await record(2, HEADER, firstSeq);
check('nor a part out of order', taken() === '0,1', taken());

await record(3, HEADER, 2);
await record(4, MORE, 2);
check('a restarted recorder opens its part, also when its first chunk was lost, and goes on in it',
  taken() === '0,1,3,4' && JSON.stringify(sent[3]?.parts) === '[0,2]', JSON.stringify(sent));
await record(5, HEADER, 5);
await record(6, MORE, 2);
check('a late chunk of an earlier part opens nothing', JSON.stringify(sent[5]?.parts) === '[0,2,5]', JSON.stringify(sent));

if (failed) { console.error(`\n❌ recording-tap: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ recording-tap: all checks passed');
process.exit(0);
