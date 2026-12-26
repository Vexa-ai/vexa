/**
 * The move to a second page, in a real Chromium with the bot's own launch flags, page scripts, capture and recorder.
 *
 * The page is a stand-in for Teams: it reads its calling config at load, as Teams does, and gives a sound stream only
 * on the second visit. What only a browser can prove: a second page opens beside the first with the same scripts in
 * it, reads its config unchanged, and sound, recording and the codec watch run on it once the first is gone.
 * Where Chromium cannot launch, the test skips and says so.
 *
 * Run: npx tsx src/wiring/tests/teams-seat.boundary.test.ts
 */
import { execSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { createServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { getJoinBrowserArgs } from '@vexa/join';
import { launchPersistentBrowser, type BrowserContext, type Page } from '@vexa/remote-browser';
import { startCaptureBridge, startRecording } from '../../capture/index.js';
import { installPageScripts } from '../../capture/page/install.js';
import { codecSeen, type CodecSeen } from '../../capture/teams-hearing.js';
import type { Invocation } from '../../config/index.js';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/activity-tap.js';
import type { JoinDriver } from '../../orchestrator/ports.js';
import type { BotRecordingSink } from '../../recording/chunk-sink.js';
import { createRefusalGate } from '../../refusal/gate.js';
import type { BotPipeline } from '../../transcription/index.js';
import { createTeamsSeat } from '../teams-seat.js';

const BOT_DIR = join(dirname(fileURLToPath(import.meta.url)), '../../..');
const BUNDLE = join(BOT_DIR, 'dist', 'browser-utils.global.js');

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));
const until = async (ms: number, ok: () => boolean): Promise<boolean> => {
  for (const end = Date.now() + ms; Date.now() < end; await sleep(200)) if (ok()) return true;
  return ok();
};

const CONFIG = JSON.stringify({ media: { audioWasmCodec: { enable: true, codec: 'SatinFB' } } });
const html = (stream: boolean): string => `<!doctype html><title>call</title><script>
  (async () => {
    window.__codecOn = (await (await fetch('/config/v1/a')).json()).media.audioWasmCodec.enable;
    if (!${stream}) return;
    const ctx = new AudioContext(), osc = ctx.createOscillator(), dst = ctx.createMediaStreamDestination();
    osc.connect(dst); osc.start();
    const a = new RTCPeerConnection(), b = new RTCPeerConnection();
    a.onicecandidate = (e) => e.candidate && b.addIceCandidate(e.candidate);
    b.onicecandidate = (e) => e.candidate && a.addIceCandidate(e.candidate);
    for (const t of dst.stream.getAudioTracks()) a.addTrack(t, dst.stream);
    await a.setLocalDescription(await a.createOffer()); await b.setRemoteDescription(a.localDescription);
    await b.setLocalDescription(await b.createAnswer()); await a.setRemoteDescription(b.localDescription);
    window.__loop = { a, b, ctx };
  })();
</script>`;

async function main(): Promise<void> {
  process.env.VEXA_RECORDING_TIMESLICE_MS = '1000';
  process.env.VEXA_TEAMS_MAIN_AUDIO_GRACE_MS = '1000';   // the stand-in's track is not named as Teams names its mix
  if (!existsSync(BUNDLE)) execSync('node build-browser-utils.mjs', { cwd: BOT_DIR, stdio: 'inherit' });
  const dataDir = mkdtempSync(join(tmpdir(), 'vexa-teams-seat-'));
  let context: BrowserContext, page: Page;
  try {
    ({ context, page } = await launchPersistentBrowser({ dataDir, headless: true, args: [...getJoinBrowserArgs(), '--no-sandbox', '--mute-audio'] }));
  } catch (e) {
    console.log(`  ⚠️ SKIP — headless Chromium unavailable in this environment: ${(e as Error).message?.split('\n')[0]}`);
    process.exit(0);
  }
  const visits: boolean[] = [];
  const server = createServer((req, res) => {
    if (req.url?.startsWith('/config/')) { res.writeHead(200, { 'content-type': 'application/json' }); res.end(CONFIG); return; }
    if (req.url !== '/call') { res.writeHead(404); res.end(); return; }
    visits.push(true);
    res.writeHead(200, { 'content-type': 'text/html' }); res.end(html(visits.length > 1));
  });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', () => r()));
  const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/call`;
  let roster: ReturnType<typeof setInterval> | undefined;
  try {
    const inv = { platform: 'teams', botName: 'Bot', nativeMeetingId: 'x' } as unknown as Invocation;
    // tsx names functions with a helper that the page does not have.
    await context.addInitScript('globalThis.__name = globalThis.__name || ((t) => t);');
    await installPageScripts(context, page, inv, Promise.resolve({ path: BUNDLE }));
    const activity = createRemoteAudioActivityTap();
    roster = setInterval(() => { activity.observeRosterScan?.({ participants: 1, named: 1, selfSeen: true }); activity.observeOtherSpeaking?.(); }, 1000);
    // The stand-in page lists nobody, so the list is given above and the page's own scan is left out.
    const heard = { ...activity, observeRosterScan: undefined };
    let frames = 0;
    const lane = new Proxy({}, { get: (_t, name) => (name === 'feedMixedAudio' ? () => { frames++; } : name === 'hintCounters' ? undefined : () => {}) }) as BotPipeline;
    const chunks: Array<{ seq: number; final: boolean; bytes: Uint8Array }> = [];
    const sink = { chunk: (_k: string, seq: number, final: boolean, _f: string, bytes: Uint8Array) => { chunks.push({ seq, final, bytes }); }, startFailed() {} } as unknown as BotRecordingSink;
    const driverFor = (p: Page): JoinDriver => ({
      async join() { await p.goto(url); return 'admitted'; },
      onRemoval: () => () => {}, async leave() {}, async withdraw() { await p.close(); },
    });
    const codecs: Array<CodecSeen | undefined> = [];
    const pagesDuring: number[] = [];
    const seat = createTeamsSeat({
      waitMs: 5000, first: page, driver: driverFor(page), driverFor,
      async openPage() {
        const next = await context.newPage();
        await next.addInitScript('window.__vexaTeamsKeepCodecs = true;');
        pagesDuring.push(context.pages().length);
        return next;
      },
      snapshot: () => activity.snapshot(), recorded: () => chunks.length > 0 });
    await seat.join.join(async () => {});
    const codecOn = () => seat.page.evaluate('window.__codecOn') as Promise<boolean>;
    await sleep(500);
    check('the first page reads its config with the codec off', await codecOn() === false);
    const stopCapture = await seat.startCapture((on) => {
      const nth = codecs.push(undefined) - 1;
      return startCaptureBridge(on, inv, lane, createRefusalGate(), undefined, undefined, heard, undefined, (s, o) => { codecs[nth] = codecSeen(s, o) ?? codecs[nth]; });
    });
    const stopRecording = await seat.startRecording((on) => startRecording(on, inv, sink));
    check('the first page: no stream, no sound, nothing recorded', frames === 0 && chunks.length === 0 && activity.snapshot().firstTrackAt === undefined);
    check('it enters again and is let in', await until(20_000, () => seat.secondEntry()?.outcome === 'let_in'), seat.secondEntry());
    check('sound comes from the second page', await until(15_000, () => frames > 0 && activity.snapshot().firstRemoteAudioAt !== undefined), frames);
    check('two pages while it asked, one after', pagesDuring.join() === '2' && context.pages().length === 1, [pagesDuring, context.pages().length]);
    check('the second page reads its config unchanged', await codecOn() === true);
    // The browser cuts chunks by time: the first may hold a single byte, so the header is read over the joined ones.
    const head = () => chunks.flatMap((c) => [...c.bytes.subarray(0, 2)]).slice(0, 2).join();
    check('its recording begins at chunk 0, with a header', await until(15_000, () => chunks.length > 1)
      && chunks[0].seq === 0 && !chunks[0].final && head() === [0x1a, 0x45].join(), chunks.map((c) => [c.seq, c.final, c.bytes.length]));
    check('the codec watch of each page is told apart', await until(40_000, () => codecs[1]?.codec === 'decoding')
      && codecs[1]?.configs_seen === 1 && codecs[1].configs_rewritten === 0, codecs);
    await stopCapture(); await stopRecording();
    check('the recording is closed once', chunks.filter((c) => c.final).length === 1 && chunks.at(-1)!.final, chunks.map((c) => [c.seq, c.final]));
    check('no third visit', visits.length === 2, visits.length);
  } finally {
    clearInterval(roster);
    await context.close().catch(() => {});
    server.close();
    rmSync(dataDir, { recursive: true, force: true });
  }
  process.exit(failed ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
