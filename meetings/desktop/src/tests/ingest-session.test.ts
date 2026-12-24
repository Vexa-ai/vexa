/**
 * L3 — one meeting, several ingest connections (stop and start, a reconnect, a reused meeting
 * number). Starts the real host on ephemeral ports with a stand-in mixed-lane transcriber, so no
 * model and no speech-to-text service are needed: the test drives the lane's callbacks itself.
 * Run: npx tsx src/tests/ingest-session.test.ts
 */
import { WebSocket } from 'ws';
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

  if (failed) { console.error(`\n❌ ingest-session (L3): ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ ingest-session (L3): several connections to one meeting keep each other\'s data.');
  process.exit(0);
}
main().catch((e) => { console.error(e); process.exit(1); });
