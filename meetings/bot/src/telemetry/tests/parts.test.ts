/**
 * The sound of a long meeting goes in numbered files while the meeting goes on.
 *   rolling.ts       each file is a whole stream, nothing is lost or doubled between them
 *   part-sender.ts   order, retries, what a dead bot leaves, and a meeting that says no
 *   wiring           the same through the real recorder, gate and transport
 * Run: npx tsx src/telemetry/tests/parts.test.ts
 */
import { appendFileSync, existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Invocation } from '../../config/index.js';
import type { CapturedFrame } from '../../orchestrator/ports.js';

const root = mkdtempSync(join(tmpdir(), 'parts-'));
process.env.VEXA_CAPTURE_SIGNAL_DIR = root;       // read as the recorder loads
const { resolvePartBytes, rollingSoundWriter } = await import('../rolling.js');
const { createPartSender } = await import('../part-sender.js');
const { createCaptureSignalRecorder } = await import('../recorder.js');
const { requestSettlement, settleUrl } = await import('../upload-transport.js');
const { createRefusalGate } = await import('../../refusal/gate.js');
const { wireTelemetry } = await import('../../wiring/telemetry.js');

type SoundPart = import('../rolling.js').SoundPart;
type PartSenderOptions = import('../part-sender.js').PartSenderOptions;

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : `  — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
const until = async (what: () => boolean): Promise<boolean> => {
  for (let i = 0; i < 300 && !what(); i++) await new Promise((r) => setTimeout(r, 10));
  return what();
};
const MIB = 1024 * 1024;
const inv = (over: Partial<Invocation> = {}): Invocation => ({
  platform: 'google_meet', connectionId: 'c', token: 't', meeting_id: 1, captureSignalEnabled: true, ...over,
} as Invocation);
const lines = (path: string): Record<string, unknown>[] =>
  readFileSync(path, 'utf8').trim().split('\n').map((l) => JSON.parse(l) as Record<string, unknown>);

console.log('\n── the setting ──');
check('unset or empty: one file', resolvePartBytes(undefined) === undefined && resolvePartBytes(' ') === undefined);
check('a size of 1 MiB or more is taken', resolvePartBytes(String(MIB)) === MIB);
check('anything else is one file', ['x', '0', '-5', '1000', 'Infinity'].every((v) => resolvePartBytes(v) === undefined));
check('a part that the size limit never lets fill up is one file', resolvePartBytes(String(4 * MIB), 4 * MIB) === undefined);

console.log('\n── numbered files ──');
{
  const dir = mkdtempSync(join(root, 'r-'));
  const parts: SoundPart[] = [];
  const recorder = createCaptureSignalRecorder(inv(), { dir, maxBufferBytes: 1, cut: { partBytes: 4000, onPart: (p) => parts.push(p) } });
  for (let i = 0; i < 40; i++) recorder.sink.captureFrame({ t: i, pcm: Buffer.alloc(320).toString('base64'), speaker: 'Zoë', rms: 0 } as unknown as CapturedFrame);
  await recorder.close();
  check('the names count from one', parts.map((p) => p.name).join() === parts.map((_, i) => `captured-signal.${String(i + 1).padStart(4, '0')}`).join() && parts.length > 2, parts.length);
  check('no file is larger than asked', parts.every((p) => p.size <= 4000));
  check('the size told is the size on disk', parts.every((p) => readFileSync(p.path).length === p.size));
  const read = parts.map((p) => lines(p.path));
  check('each begins with the same header', read.every((l) => JSON.stringify(l[0]) === JSON.stringify(read[0][0]) && l[0].seq === undefined));
  check('every frame is there once and in order', read.flatMap((l) => l.slice(1)).map((f) => f.seq).join() === [...Array(40).keys()].join());
  check('no unnumbered file is left', !existsSync(recorder.path));
}
{
  const dir = mkdtempSync(join(root, 's-'));
  const parts: SoundPart[] = [];
  const recorder = createCaptureSignalRecorder(inv(), { dir, cut: { partBytes: MIB, onPart: (p) => parts.push(p) } });
  recorder.sink.captureFrame({ t: 1, pcm: 'AAAA', seq: 0, rms: 0 } as unknown as CapturedFrame);
  await recorder.close();
  check('a short meeting keeps one file with its plain name', parts.length === 0 && existsSync(recorder.path));
}
{
  const path = join(mkdtempSync(join(root, 'e-')), 'x.captured-signal.jsonl');
  writeFileSync(path, 'H\n');
  const parts: SoundPart[] = [];
  const writer = rollingSoundWriter({ path, header: 'H\n', partBytes: 6, onPart: (p) => parts.push(p) });
  await writer.append('aaa\n');
  rmSync(join(path, '..'), { recursive: true });
  await writer.append('bbb\n').catch(() => {});
  check('a file that cannot be renamed is not told to be full', parts.length === 0);
}

{
  const sizes = async (random: number): Promise<number[]> => {
    const path = join(mkdtempSync(join(root, 'f-')), 'x.captured-signal.jsonl');
    writeFileSync(path, 'H\n');
    const parts: SoundPart[] = [];
    const writer = rollingSoundWriter({ path, header: 'H\n', partBytes: 4 * MIB, onPart: (p) => parts.push(p), random: () => random });
    for (let i = 0; i < 24; i++) await writer.append(`${'a'.repeat(MIB / 2 - 100)}\n`);
    await writer.end();
    return parts.slice(0, 2).map((p) => Math.round(p.size / MIB * 2) / 2);
  };
  check('the first file is of any size up to the asked one, the next of that size', (await sizes(0)).join() === '1,4' && (await sizes(0.5)).join() === '2.5,4', [await sizes(0), await sizes(0.5)]);
}

console.log('\n── sending ──');
/** A sender over a list of files, and what reached the "server". */
function bench(over: Partial<PartSenderOptions> = {}) {
  const dir = mkdtempSync(join(root, 'b-'));
  const tapePath = join(dir, 'c.captured-signal.jsonl');
  const took: string[] = [];
  const state = { down: false, open: true, released: 0, withdrawals: 0, withdrawFails: 0, kept: 0, keepFails: 0 };
  const sender = createPartSender({
    inv: inv(), url: 'http://x', settleUrl: 'http://x', tapePath, retryMs: 20, withdrawRetryMs: 20,
    mayLeave: () => state.open, canSayNo: () => true,
    released: (n) => { state.released += n; },
    upload: async (part) => { if (state.down) throw new Error('down'); took.push(part); },
    settle: async (keep) => { if (keep) { state.kept++; if (state.keepFails-- > 0) throw new Error('down'); return 'closed'; } state.withdrawals++; if (state.withdrawFails-- > 0) throw new Error('down'); return 'withdrawn'; },
    ...over,
  });
  const file = (n: number): SoundPart => {
    const name = `captured-signal.000${n}`;
    const path = join(dir, `c.${name}.jsonl`);
    writeFileSync(path, 'H\n12345\n');
    return { name, path, size: 8, headerBytes: 2 };
  };
  return { sender, took, state, file, dir, beside: (part: string, text: string) => appendFileSync(join(dir, `c.${part}`), text) };
}
{
  const b = bench();
  b.beside('stt.jsonl', 'a\n');
  b.beside('botlog.txt', 'a\n');
  b.sender.add(b.file(1));
  check('a full file goes at once, and the small files beside it', await until(() => b.took.length === 3), b.took);
  check('it leaves the disk and the budget has room again', !readdirSync(b.dir).some((f) => f.includes('0001')) && b.state.released === 6);
  b.beside('stt.jsonl', 'b\n');
  b.sender.add(b.file(2));
  check('with the next one go only those that grew', await until(() => b.took.length === 5) && b.took.slice(3).join() === 'captured-signal.0002,stt', b.took);
  check('nothing is missing at the end', JSON.stringify(await b.sender.finish()) === '{"parts":2,"missing":[]}');
}
{
  const b = bench();
  b.state.down = true;
  b.sender.add(b.file(1));
  b.sender.add(b.file(2));
  await new Promise((r) => setTimeout(r, 50));
  check('a server that is down gets nothing and the files stay', b.took.length === 0 && readdirSync(b.dir).length === 2);
  b.state.down = false;
  check('when it is back they go in order', await until(() => b.took.length === 2) && b.took.join() === 'captured-signal.0001,captured-signal.0002', b.took);
}
{
  // The server stored the file and its answer was lost.
  const seen: string[] = [];
  const b = bench({ upload: async (part, path) => { seen.push(part + readFileSync(path, 'utf8')); if (seen.length === 1) throw new Error('answer lost'); } });
  b.sender.add(b.file(1));
  check('it is sent again under the same number with the same bytes', await until(() => seen.length === 2) && seen[0] === seen[1], seen);
}
{
  const b = bench();
  b.state.down = true;
  b.sender.add(b.file(1));
  check('what could not be sent is named at the end', JSON.stringify(await b.sender.finish()) === '{"parts":1,"missing":["captured-signal.0001"]}');
}

{
  const b = bench({ upload: (_p, _f, _s, signal) => new Promise((_, no) => { signal?.addEventListener('abort', () => no(new Error('late'))); }), finishMs: 30 });
  for (const n of [1, 2, 3]) b.sender.add(b.file(n));
  check('a slow server cannot hold the end up', (await b.sender.finish()).missing.length === 3);
}

console.log('\n── the last word ──');
{
  const b = bench();
  b.sender.add(b.file(1));
  await b.sender.finish();
  check('until the bot says so the parts are not the server\'s to keep', b.state.kept === 0);
  b.state.keepFails = 1;
  await b.sender.keep();
  check('it says so at the end, again when that failed', b.state.kept === 2, b.state);
}
{
  const b = bench();
  b.sender.add(b.file(1));
  await until(() => b.took.length === 1);
  b.state.withdrawFails = 99;
  b.sender.withdraw();
  await b.sender.finish();
  await b.sender.keep();
  check('a no that could not be passed on is not followed by it', b.state.kept === 0 && b.state.withdrawals > 0, b.state);
}

console.log('\n── a meeting that says no ──');
{
  const b = bench();
  b.sender.add(b.file(1));
  await until(() => b.took.length === 1);
  b.state.withdrawFails = 2;
  b.sender.withdraw();
  check('the server is asked to delete until it has', await until(() => b.state.withdrawals === 3), b.state);
  b.sender.add(b.file(2));
  await new Promise((r) => setTimeout(r, 30));
  check('a file that fills up afterwards is deleted, not sent', b.took.length === 1 && readdirSync(b.dir).length === 0, readdirSync(b.dir));
  await b.sender.finish();
  check('and nothing is asked twice', b.state.withdrawals === 3);
}
{
  let stopped = false;
  const b = bench({ upload: (_p, _f, _s, signal) => new Promise((_, no) => { signal?.addEventListener('abort', () => { stopped = true; no(new Error('stopped')); }); }) });
  b.sender.add(b.file(1));
  await until(() => true);
  b.sender.withdraw();
  await b.sender.finish();
  check('one on its way is cut off, and withdrawn all the same', stopped && b.state.withdrawals === 1, b.state);
}
{
  const b = bench();
  b.state.open = false;
  b.sender.add(b.file(1));
  await new Promise((r) => setTimeout(r, 20));
  b.sender.withdraw();
  await b.sender.finish();
  check('nothing was sent: nobody is asked', b.took.length === 0 && b.state.withdrawals === 0 && readdirSync(b.dir).length === 0);
}
{
  const b = bench();
  b.sender.add(b.file(1));
  await until(() => b.took.length === 1);
  b.state.withdrawFails = 1;
  b.sender.withdraw();
  await b.sender.finish();
  check('a request that failed is made once more at the end', b.state.withdrawals === 2, b.state);
}

{
  const b = bench();
  b.state.down = true;
  b.sender.add(b.file(1));
  await b.sender.finish();
  b.sender.withdraw();
  await b.sender.finish();
  check('a no after the last attempt still takes the file off the disk', readdirSync(b.dir).length === 0 && b.state.withdrawals > 0, b.state);
}

console.log('\n── through the recorder, the gate and the transport ──');
{
  const stored = new Map<string, string>();
  let withdrawn = 0, kept = 0;
  const canSayNo = new Set<string>();
  let refuseWith: string | undefined;
  let atUpload: (() => void) | undefined, atLastWord: (() => void) | undefined;
  const server = createServer((req, res) => {
    const got: Buffer[] = [];
    req.on('data', (c) => got.push(c as Buffer));
    req.on('end', () => {
      const body = Buffer.concat(got).toString('utf8');
      if (req.url === '/internal/recordings/signal/settle') {
        if (refuseWith) { res.statusCode = 404; res.end(refuseWith); return; }
        if (req.headers.authorization !== 'Bearer t' || !JSON.parse(body).session_uid) { res.statusCode = 401; res.end(); return; }
        if (JSON.parse(body).keep) { kept++; atLastWord?.(); } else { withdrawn++; stored.clear(); }
      } else {
        const part = /"part":"([^"]+)"/.exec(body)![1];
        canSayNo.add(String(JSON.parse(/\{"meeting_id".*\}/.exec(body)![0]).can_say_no));
        if (withdrawn) { res.statusCode = 410; res.end(); return; }
        stored.set(part, body.split('\r\n\r\n')[2].split('\r\n--')[0]);
        atUpload?.();
      }
      res.end('{}');
    });
  });
  await new Promise<void>((ready) => { server.listen(0, '127.0.0.1', ready); });
  const recordingUploadUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}/internal/recordings/upload`;
  check('the last word goes beside the upload', settleUrl(recordingUploadUrl)?.endsWith('/internal/recordings/signal/settle') === true);
  check('an address we do not know has none', settleUrl('http://x/up') === undefined && settleUrl(undefined) === undefined);

  const ask = (): Promise<boolean> => requestSettlement(inv(), settleUrl(recordingUploadUrl)!, false).then(() => true, () => false);
  refuseWith = '{"detail":"Not Found"}';
  check('a server without the address has deleted nothing', !await ask());
  refuseWith = '{"detail":"Meeting data was deleted"}';
  check('one that does not know the meeting any more has', await ask());
  refuseWith = undefined;

  const start = (connectionId: string, mayRefuse = true, partBytes: number | '' = MIB) => {
    const gate = createRefusalGate();
    const telemetry = wireTelemetry(inv({ connectionId, recordingUploadUrl }), { VEXA_CAPTURE_SIGNAL_PART_BYTES: String(partBytes) },
      { publish: async () => {} } as never, undefined);
    telemetry.dropTapeUnlessOpen(gate, mayRefuse);
    let t = 0;
    const hear = (n: number): void => {
      for (let i = 0; i < n; i++) telemetry.sink?.captureFrame({ t: t++, pcm: Buffer.alloc(300 * 1024).toString('base64'), speaker: 'S', rms: 0 } as unknown as CapturedFrame);
    };
    return { gate, telemetry, hear };
  };
  const mine = (id: string): string[] => readdirSync(root).filter((f) => f.startsWith(`${id}.`));

  const long = start('long', false);
  long.hear(12);
  check('parts arrive while the meeting goes on: a bot killed now leaves them', await until(() => stored.has('captured-signal.0002')), [...stored.keys()]);
  long.hear(2);
  await long.telemetry.close();
  const sound = [...stored.keys()].filter((k) => k.startsWith('captured-signal')).sort();
  const frames = sound.flatMap((k) => stored.get(k)!.trim().split('\n').slice(1)).map((l) => JSON.parse(l).t);
  check('together they are the whole meeting', frames.join() === [...Array(14).keys()].join(), frames);
  check('the copy says how many there are', stored.get('observations')?.includes(`"kind":"tape-parts","parts":${sound.length},"missing":[]`) === true, stored.get('observations'));

  check('the server is told that nobody could say no, and at the end that it may keep them', kept === 1 && canSayNo.has('false') && !canSayNo.has('true'), [...canSayNo]);

  stored.clear();
  const no = start('no');
  no.hear(12);
  await until(() => stored.size > 0);
  no.gate.closeAll('participant_refused');
  check('a no in the meeting deletes them at once, before the end', await until(() => withdrawn === 1) && stored.size === 0, [...stored.keys()]);
  await no.telemetry.close();
  check('and nothing is sent at the end or left on the disk', stored.size === 0 && mine('no').length === 0 && kept === 1, mine('no'));
  check('that somebody could was told with each part', canSayNo.has('true'));

  for (const [id, partBytes] of [['whole', ''], ['short', 64 * MIB]] as const) {
    withdrawn = kept = 0;
    stored.clear();
    const late = start(id, true, partBytes);
    late.hear(1);
    late.telemetry.observe('test', { kind: 'x' });
    atUpload = () => { atUpload = undefined; late.gate.closeAll('participant_refused'); };
    await late.telemetry.close();
    check(`${id}: a no while the copy goes at the end deletes what arrived and stops the rest`,
      withdrawn === 1 && stored.size === 0 && kept === 0 && mine(id).length === 0, { withdrawn, kept, stored: [...stored.keys()], disk: mine(id) });
  }
  {
    withdrawn = kept = 0;
    const quiet = start('quiet', true, '');
    quiet.hear(1);
    await quiet.telemetry.close();
    check('a copy that went whole has no last word to wait for', stored.has('captured-signal') && withdrawn === 0 && kept === 0, { withdrawn, kept });
  }
  {
    withdrawn = kept = 0;
    stored.clear();
    const last = start('last');
    last.hear(6);
    atLastWord = () => { atLastWord = undefined; last.gate.closeAll('participant_refused'); };
    await last.telemetry.close();
    check('a no while the last word is on its way is passed on before the bot is gone',
      kept === 1 && withdrawn === 1 && stored.size === 0 && mine('last').length === 0, { withdrawn, kept, disk: mine('last') });
  }
  server.close();
  server.closeAllConnections();
}

rmSync(root, { recursive: true, force: true });
process.exit(failed ? 1 : 0);
