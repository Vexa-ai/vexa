/**
 * L3 — one meeting, several ingest connections (stop and start, a reconnect, a reused meeting
 * number). Starts the real host on ephemeral ports with a stand-in mixed-lane transcriber, so no
 * model and no speech-to-text service are needed: the test drives the lane's callbacks itself.
 * Run: npx tsx src/tests/ingest-session.test.ts
 */
import { mkdtempSync, readdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { WebSocket } from 'ws';
import { encodeRecordingChunk } from '@vexa/capture-codec';
import { buildRecordingMaster } from '@vexa/recording';
import type { ChunkedTranscriberCallbacks, ChunkSegment } from '@vexa/mixed-pipeline';
import { startDesktop, type DesktopOptions } from '../desktop.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** The callbacks of every mixed lane the host made, in order: [mix, mic] per connection. */
function standIn() {
  const lanes: ChunkedTranscriberCallbacks[] = [];
  const make: NonNullable<DesktopOptions['mixedTranscriber']> = async (cb) => {
    lanes.push(cb);
    return { feedAudio() { /* */ }, recordHint() { /* */ }, async dispose() { /* */ } };
  };
  return { lanes, make };
}
/** A 44-byte WAV header + payload (16 kHz mono s16le), the recording.v1 `wav` format. */
function wavChunk(payload: number[]): Uint8Array {
  const buf = Buffer.alloc(44 + payload.length);
  buf.write('RIFF', 0, 'ascii'); buf.writeUInt32LE(36 + payload.length, 4); buf.write('WAVE', 8, 'ascii');
  buf.write('fmt ', 12, 'ascii'); buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20); buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(16000, 24); buf.writeUInt32LE(32000, 28); buf.writeUInt16LE(2, 32); buf.writeUInt16LE(16, 34);
  buf.write('data', 36, 'ascii'); buf.writeUInt32LE(payload.length, 40); Buffer.from(payload).copy(buf, 44);
  return new Uint8Array(buf);
}
const rec = (seq: number, isFinal: boolean, bytes: Uint8Array) => Buffer.from(encodeRecordingChunk(seq, isFinal, 'wav', bytes));
const turn = (segmentId: string, text: string, startMs: number): ChunkSegment => ({ segmentId, text, startMs, endMs: startMs + 1000, language: 'en' });

async function connect(port: number, platform: string, native: string): Promise<WebSocket> {
  const ws = new WebSocket(`ws://localhost:${port}/ingest?platform=${platform}&native_meeting_id=${native}`);
  await new Promise<void>((res, rej) => {
    ws.on('message', (d) => { try { if (JSON.parse(d.toString()).type === 'ready') res(); } catch { /* */ } });
    ws.on('error', rej);
  });
  return ws;
}
async function closed(ws: WebSocket): Promise<void> {
  if (ws.readyState === WebSocket.CLOSED) return;
  await new Promise<void>((r) => { ws.on('close', () => r()); ws.close(); });
  await sleep(50);
}

async function main(): Promise<void> {
  console.log('\n=== two connections to one Zoom meeting ===');
  {
    const s = standIn();
    const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true, txUrl: 'http://stt.test', mixedTranscriber: s.make });
    const platform = 'zoom', native = '81234567890';
    const a = await connect(desk.ingestPort, platform, native);
    s.lanes[0].publish('Ann', [turn('turn:0:0', 'first connection, first turn', 0)], []);
    s.lanes[1].publish('You', [turn('turn:0:0', 'first connection, my turn', 500)], []);
    await closed(a);
    const b = await connect(desk.ingestPort, platform, native);
    s.lanes[2].publish('Ann', [turn('turn:0:0', 'second connection, first turn', 0)], []);
    s.lanes[3].publish('You', [turn('turn:0:0', 'second connection, my turn', 500)], []);
    const tr = await (await fetch(`http://localhost:${desk.gatewayPort}/transcripts/${platform}/${native}`)).json() as any;
    const texts = (tr.segments || []).map((x: any) => x.text);
    check('the transcript holds the turns of both connections', texts.length === 4, JSON.stringify(texts));
    check('the first connection\'s turns are kept', texts.includes('first connection, first turn') && texts.includes('first connection, my turn'), JSON.stringify(texts));
    const ids = (tr.segments || []).map((x: any) => x.segment_id);
    check('every segment id is distinct', new Set(ids).size === ids.length, JSON.stringify(ids));
    await closed(b);
    await desk.close();
  }

  console.log('\n=== two recorded sessions of one meeting ===');
  {
    const dir = mkdtempSync(join(tmpdir(), 'vexa-rec-runs-'));
    const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true, recordingsDir: dir });
    const platform = 'google_meet', native = 'rec-two-sessions';
    const first = wavChunk([1, 2, 3, 4]), second = wavChunk([5, 6, 7, 8]);
    const a = await connect(desk.ingestPort, platform, native);
    a.send(rec(0, false, first));
    await sleep(100);
    await closed(a);                                   // a close with no is_final still finishes the master
    const b = await connect(desk.ingestPort, platform, native);
    b.send(rec(0, false, second));
    b.send(rec(1, true, new Uint8Array(0)));
    await sleep(200);
    const base = `http://localhost:${desk.gatewayPort}/recordings/${platform}/${native}`;
    const get = async (q: string) => { const r = await fetch(base + q); return { status: r.status, parts: r.headers.get('x-recording-parts'), bytes: Buffer.from(await r.arrayBuffer()) }; };
    const one = await get('?part=1'), two = await get('?part=2'), newest = await get('');
    check('the first session\'s recording is served whole', one.status === 200 && Buffer.compare(one.bytes, buildRecordingMaster('wav', [Buffer.from(first)])) === 0, `status ${one.status}, ${one.bytes.length}B`);
    check('the second session\'s recording is served whole', two.status === 200 && Buffer.compare(two.bytes, buildRecordingMaster('wav', [Buffer.from(second)])) === 0, `status ${two.status}, ${two.bytes.length}B`);
    check('the newest is served with no part named, and two parts are counted', Buffer.compare(newest.bytes, two.bytes) === 0 && newest.parts === '2', `parts ${newest.parts}`);
    const expose = (await fetch(base)).headers.get('access-control-expose-headers') || '';
    check('a page may read the count', /X-Recording-Parts/i.test(expose), expose);
    const player = await (await fetch(`${base}/player?part=1`)).text();
    check('the player plays the part it is given', player.includes(`src="/recordings/${platform}/${native}?part=1"`), player.slice(0, 0));
    await closed(b);
    await desk.close();
    rmSync(dir, { recursive: true, force: true });
  }

  console.log('\n=== two meetings whose numbers read alike on disk ===');
  {
    const dir = mkdtempSync(join(tmpdir(), 'vexa-rec-names-'));
    const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true, recordingsDir: dir });
    const x = wavChunk([9, 9, 9, 9]), y = wavChunk([7, 7, 7, 7]);
    for (const [native, bytes] of [['a b', x], ['a_b', y]] as const) {
      const ws = await connect(desk.ingestPort, 'zoom', encodeURIComponent(native));
      ws.send(rec(0, false, bytes)); ws.send(rec(1, true, new Uint8Array(0)));
      await sleep(150);
      await closed(ws);
    }
    const got = Buffer.from(await (await fetch(`http://localhost:${desk.gatewayPort}/recordings/zoom/${encodeURIComponent('a b')}`)).arrayBuffer());
    check('each meeting is served its own recording', Buffer.compare(got, buildRecordingMaster('wav', [Buffer.from(x)])) === 0, `${got.length}B`);
    await desk.close();
    rmSync(dir, { recursive: true, force: true });
  }

  console.log('\n=== the old connection closes after the new one started ===');
  {
    const dir = mkdtempSync(join(tmpdir(), 'vexa-rec-overlap-'));
    const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true, recordingsDir: dir });
    const platform = 'google_meet', native = 'rec-overlap';
    const first = wavChunk([1, 1, 1, 1]), second = wavChunk([2, 2, 2, 2]);
    const a = await connect(desk.ingestPort, platform, native);
    a.send(rec(0, false, first));
    await sleep(100);
    const b = await connect(desk.ingestPort, platform, native);
    b.send(rec(0, false, second));
    await sleep(100);
    await closed(a);                                   // the old close arrives late
    const bots = await (await fetch(`http://localhost:${desk.gatewayPort}/bots`)).json() as any;
    const status = bots.meetings.find((m: any) => m.native_meeting_id === native)?.status;
    check('the meeting stays active while the new connection runs', status === 'active', String(status));
    b.send(rec(1, true, new Uint8Array(0)));
    await sleep(200);
    const base = `http://localhost:${desk.gatewayPort}/recordings/${platform}/${native}`;
    const one = Buffer.from(await (await fetch(`${base}?part=1`)).arrayBuffer());
    const two = Buffer.from(await (await fetch(`${base}?part=2`)).arrayBuffer());
    check('the old connection\'s recording is its own, whole', Buffer.compare(one, buildRecordingMaster('wav', [Buffer.from(first)])) === 0, `${one.length}B`);
    check('the new connection\'s recording is its own, whole', Buffer.compare(two, buildRecordingMaster('wav', [Buffer.from(second)])) === 0, `${two.length}B`);
    await closed(b);
    await desk.close();
    rmSync(dir, { recursive: true, force: true });
  }

  console.log('\n=== connections that overlap while a transcriber loads ===');
  {
    let delayMs = 0;
    const make: NonNullable<DesktopOptions['mixedTranscriber']> = async () => {
      await sleep(delayMs);
      return { feedAudio() { /* */ }, recordHint() { /* */ }, async dispose() { /* */ } };
    };
    const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true, txUrl: 'http://stt.test', mixedTranscriber: make });
    const platform = 'zoom', native = 'overlap-loading';
    const gw = `http://localhost:${desk.gatewayPort}`;
    const status = async () => (await (await fetch(`${gw}/bots`)).json() as any).meetings.find((m: any) => m.native_meeting_id === native)?.status;
    const open = (): Promise<WebSocket> => new Promise((r) => { const ws = new WebSocket(`ws://localhost:${desk.ingestPort}/ingest?platform=${platform}&native_meeting_id=${native}`); ws.on('open', () => r(ws)); });
    const end = () => fetch(`${gw}/extension/sessions/end`, { method: 'POST', body: JSON.stringify({ platform, native_meeting_id: native }) });
    const isClosed = (ws: WebSocket) => new Promise<boolean>((r) => { if (ws.readyState === WebSocket.CLOSED) return r(true); ws.on('close', () => r(true)); setTimeout(() => r(false), 500); });

    const a = await connect(desk.ingestPort, platform, native);
    delayMs = 300;
    const b = await open();                            // B's transcribers are still loading
    await closed(a);
    check('the old connection closing during the new one\'s load leaves the meeting active', (await status()) === 'active', String(await status()));
    await sleep(800);                                  // B is ready
    await end();
    check('Stop ends the new connection', await isClosed(b));

    delayMs = 400;
    const c = await open();                            // C loads slowly …
    delayMs = 0;
    const d = await connect(desk.ingestPort, platform, native);   // … D, opened after it, is ready first
    await sleep(1000);                                 // C is ready now
    await end();
    check('a connection that finishes loading later does not take the meeting from a newer one', await isClosed(d));
    c.close();
    await closed(d);
    await desk.close();
  }

  console.log('\n=== a meeting stopped and started again ===');
  {
    const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true });
    const platform = 'google_meet', native = 'again';
    const status = async () => (await (await fetch(`http://localhost:${desk.gatewayPort}/bots`)).json() as any)
      .meetings.find((m: any) => m.native_meeting_id === native)?.status;
    await closed(await connect(desk.ingestPort, platform, native));
    check('a stopped meeting is completed', (await status()) === 'completed', String(await status()));
    const again = await connect(desk.ingestPort, platform, native);
    check('started again, it is active', (await status()) === 'active', String(await status()));
    const health = await (await fetch(`http://localhost:${desk.gatewayPort}/health`)).json() as any;
    check('and counted as a live session', health.live_sessions === 1, JSON.stringify(health.live_sessions));
    await closed(again);
    await desk.close();
  }

  console.log('\n=== the client goes while the transcriber loads ===');
  {
    const slow: NonNullable<DesktopOptions['mixedTranscriber']> = async () => {
      await sleep(200);
      return { feedAudio() { /* */ }, recordHint() { /* */ }, async dispose() { /* */ } };
    };
    const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true, txUrl: 'http://stt.test', noSignalMs: 100, mixedTranscriber: slow });
    const platform = 'zoom', native = 'gone-early';
    const live = new WebSocket(`ws://localhost:${desk.gatewayPort}/ws`, ['vexa.v1']);
    const health: any[] = [];
    await new Promise<void>((r) => live.on('open', () => r()));
    live.on('message', (d) => { try { const m = JSON.parse(d.toString()); if (m.type === 'health') health.push(m); } catch { /* */ } });
    live.send(JSON.stringify({ action: 'subscribe', meetings: [{ platform, native_meeting_id: native }] }));
    await sleep(50);
    const ws = new WebSocket(`ws://localhost:${desk.ingestPort}/ingest?platform=${platform}&native_meeting_id=${native}`);
    await new Promise<void>((r) => ws.on('open', () => r()));
    await closed(ws);                                  // gone before the transcriber is ready
    await sleep(800);
    check('no no-signal fault is reported for a connection that is gone', !health.some((h) => h.kind === 'no-signal'), JSON.stringify(health));
    const bots = await (await fetch(`http://localhost:${desk.gatewayPort}/bots`)).json() as any;
    const status = bots.meetings.find((m: any) => m.native_meeting_id === native)?.status;
    check('the meeting is completed', status === 'completed', String(status));
    live.close();
    await desk.close();
  }

  console.log('\n=== the host closes with an ingest connection open ===');
  {
    const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true });
    const ws = await connect(desk.ingestPort, 'google_meet', 'open-at-close');
    const gone = new Promise<boolean>((r) => { ws.on('close', () => r(true)); setTimeout(() => r(false), 1000); });
    await desk.close();
    check('the ingest connection is closed', await gone, `readyState ${ws.readyState}`);
  }
  {
    const dir = mkdtempSync(join(tmpdir(), 'vexa-rec-close-'));
    const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true, recordingsDir: dir });
    const ws = await connect(desk.ingestPort, 'google_meet', 'recording-at-close');
    ws.send(rec(0, false, wavChunk([3, 3, 3, 3])));
    await sleep(100);
    await desk.close();
    check('when close() returns, the open session\'s recording is on disk', readdirSync(dir).some((f) => f.endsWith('.wav')), JSON.stringify(readdirSync(dir)));
    rmSync(dir, { recursive: true, force: true });
  }

  console.log('\n=== a transcriber that cannot start ===');
  {
    const desk = await startDesktop({ ingestPort: 0, gatewayPort: 0, quiet: true, txUrl: 'http://stt.test',
      mixedTranscriber: async () => { throw new Error('segmentation model did not load'); } });
    const platform = 'teams', native = 'no-model';
    const live = new WebSocket(`ws://localhost:${desk.gatewayPort}/ws`, ['vexa.v1']);
    const health: any[] = [];
    await new Promise<void>((r) => live.on('open', () => r()));
    live.on('message', (d) => { try { const m = JSON.parse(d.toString()); if (m.type === 'health') health.push(m); } catch { /* */ } });
    live.send(JSON.stringify({ action: 'subscribe', meetings: [{ platform, native_meeting_id: native }] }));
    await sleep(50);
    const ws = new WebSocket(`ws://localhost:${desk.ingestPort}/ingest?platform=${platform}&native_meeting_id=${native}`);
    const code = await new Promise<number>((r) => { ws.on('close', (c) => r(c)); ws.on('error', () => { /* */ }); });
    await sleep(50);
    check('the connection is closed with a server error', code === 1011, String(code));
    check('a health frame names the fault', health.some((h) => h.kind === 'transcriber-start' && /did not load/.test(h.detail)), JSON.stringify(health));
    const res = await fetch(`http://localhost:${desk.gatewayPort}/health`);
    check('the host still answers', res.status === 200, String(res.status));
    const bots = await (await fetch(`http://localhost:${desk.gatewayPort}/bots`)).json() as any;
    const status = bots.meetings.find((m: any) => m.native_meeting_id === native)?.status;
    check('the meeting is not left active', status === 'completed', String(status));
    live.close();
    await desk.close();
  }

  if (failed) { console.error(`\n❌ ingest-session (L3): ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ ingest-session (L3): several connections to one meeting keep each other\'s data.');
  process.exit(0);
}
main().catch((e) => { console.error(e); process.exit(1); });
