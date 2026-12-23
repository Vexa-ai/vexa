/**
 * wav-chunks — the WAV master is assembled from ordinary WAV files, not only from 44-byte-header
 * ones. The Python twin is pinned by meeting-api's test_recordings_wav_chunks.py.
 */
import { buildRecordingMaster } from '../recording-codec';

let failed = 0;
const check = (name: string, ok: boolean, detail = '') => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : `  — ${detail}`}`);
  if (!ok) failed++;
};
/** The master, or the error text: a throw is a failed check here, not a crash of the file. */
const master = (...chunks: Buffer[]): Buffer | string => {
  try { return buildRecordingMaster('wav', chunks); } catch (e) { return (e as Error).message; }
};
const same = (got: Buffer | string, want: Buffer): boolean => typeof got !== 'string' && got.equals(want);

const riffChunk = (id: string, body: Buffer, declared = body.length): Buffer => {
  const head = Buffer.alloc(8);
  head.write(id, 0, 'ascii');
  head.writeUInt32LE(declared, 4);
  return Buffer.concat([head, body, Buffer.alloc(body.length & 1)]);
};
const riff = (...parts: Buffer[]): Buffer => {
  const body = Buffer.concat([Buffer.from('WAVE', 'ascii'), ...parts]);
  const head = Buffer.alloc(8);
  head.write('RIFF', 0, 'ascii');
  head.writeUInt32LE(body.length, 4);
  return Buffer.concat([head, body]);
};
/** 16 kHz mono 16-bit PCM. */
const pcmFmt = Buffer.from([1, 0, 1, 0, 0x80, 0x3e, 0, 0, 0, 0x7d, 0, 0, 2, 0, 16, 0]);
const a = Buffer.alloc(8, 0xa1);
const b = Buffer.alloc(8, 0xb2);
const plain = (data: Buffer): Buffer => riff(riffChunk('fmt ', pcmFmt), riffChunk('data', data));
const want = plain(Buffer.concat([a, b]));

check('44-byte-header chunks: unchanged', same(master(plain(a), plain(b)), want), String(master(plain(a), plain(b))));

const list = riffChunk('LIST', Buffer.from('INFOISFT\x05\0\0\0Lavf6', 'latin1'));   // odd length: padded
const tagged = (data: Buffer): Buffer => riff(riffChunk('fmt ', pcmFmt), list, riffChunk('data', data));
check('a LIST chunk before the data leaves no byte in the master',
  same(master(tagged(a), tagged(b)), want), String(master(tagged(a), tagged(b))));

const trailing = (data: Buffer): Buffer => riff(riffChunk('fmt ', pcmFmt), riffChunk('data', data), list);
check('nor does one after the data', same(master(trailing(a), trailing(b)), want), String(master(trailing(a), trailing(b))));

const streamed = (data: Buffer): Buffer => riff(riffChunk('fmt ', pcmFmt), riffChunk('data', data, 0xffffffff));
check('a placeholder data size takes the rest of the file',
  same(master(streamed(a), streamed(b)), want), String(master(streamed(a), streamed(b))));

const extensibleFmt = Buffer.concat([Buffer.from([0xfe, 0xff]), pcmFmt.subarray(2),
  Buffer.from([22, 0, 16, 0, 4, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0x10, 0, 0x80, 0, 0, 0xaa, 0, 0x38, 0x9b, 0x71])]);
const extensible = (data: Buffer): Buffer => riff(riffChunk('fmt ', extensibleFmt), riffChunk('data', data));
check('an extensible header becomes the plain header of its subformat',
  same(master(extensible(a), extensible(b)), want), String(master(extensible(a), extensible(b))));

check('bytes with no data chunk are refused',
  typeof master(riff(riffChunk('fmt ', pcmFmt), list)) === 'string');

if (failed) { console.error(`\n❌ wav-chunks: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ wav-chunks: ordinary WAV files assemble into one canonical master.');
