/**
 * Teams codec guard — the boundary, in a real headless Chromium.
 *
 * The unit test (mixed-capture-core/src/teams/tests/codec-guard.test.ts) proves the rewrite on Node's
 * fetch types. What only a browser can prove is the WIRING the bot depends on:
 *
 *   1. the guard is in place at DOCUMENT START, so a page script that fetches the calling config
 *      the moment it loads — as Teams does — already reads `audioWasmCodec.enable === false`;
 *      in the top document AND in an iframe (init scripts run per frame);
 *   2. a gzip-encoded config (as Teams' CDN serves it) is rewritten too;
 *   3. every other request the page makes is untouched;
 *   4. the codec watch reads the negotiated inbound codec from a real RTCPeerConnection created
 *      through the remote-audio hook: an Opus loopback reports `audio/opus … decoding`.
 *
 * It loads the SAME prebuilt bundle the bot injects and the SAME init script launchBrowser adds
 * (TEAMS_CODEC_GUARD_INIT), against a loopback HTTP fixture server (a real server, so a gzip body
 * is decoded by Chromium exactly as on the wire) — no internet, no meeting.
 * Where headless Chromium cannot launch the test SKIPS LOUDLY with exit 0, like the other
 * boundary tests.
 *
 * Run: npx tsx src/capture/page/tests/teams-codec-guard.boundary.test.ts
 */
import '../../../../scripts/test-clock.mjs';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { createServer, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { execSync } from 'node:child_process';
import { gzipSync } from 'node:zlib';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { launchPersistentBrowser, type BrowserContext } from '@vexa/remote-browser';
import { TEAMS_CODEC_GUARD_INIT } from '../../page/install.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const BOT_DIR = join(HERE, '../../../..');
const BUNDLE = join(BOT_DIR, 'dist', 'browser-utils.global.js');

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

const SATIN = JSON.stringify({
  SkypeWebMedia: { mediaAgent: {
    useInsertableStreams: { audioWasmCodec: { enable: true, codec: 'SatinFB' } },
    useInsertableStreamsMultiparty: { audioWasmCodec: { enable: true, codec: 'MUCHv2' } },
  } },
});
/** Teams-shaped: reads the config at load, records what it saw, then asks something unrelated. */
const PAGE_SCRIPT = `
  window.__seen = {};
  (async () => {
    try {
      const plain = await (await fetch('/config/v1/Skype/1415_1.1.1.1?environment=prod')).json();
      const gz = await (await fetch(new Request('/config/v2/Skype/gz'))).json();
      const other = await (await fetch('/api/other')).json();
      window.__seen = {
        plain: plain.SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec.enable,
        multi: plain.SkypeWebMedia.mediaAgent.useInsertableStreamsMultiparty.audioWasmCodec.enable,
        gz: gz.SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec.enable,
        other: other.SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec.enable,
      };
    } catch (e) { window.__seen = { error: String(e) }; }
  })();`;
const HTML = (inner: string) => `<!doctype html><html><head><script>${PAGE_SCRIPT}</script></head><body>${inner}</body></html>`;

async function main(): Promise<void> {
  if (!existsSync(BUNDLE)) execSync('node build-browser-utils.mjs', { cwd: BOT_DIR, stdio: 'inherit' });
  const dataDir = mkdtempSync(join(tmpdir(), 'vexa-teams-codec-'));
  let context: BrowserContext;
  let page;
  const servers: Server[] = [];
  try {
    ({ context, page } = await launchPersistentBrowser({
      dataDir, headless: true,
      args: ['--no-sandbox', '--mute-audio', '--use-fake-ui-for-media-stream', '--autoplay-policy=no-user-gesture-required'],
    }));
  } catch (e) {
    console.log(`  ⚠️ SKIP — headless Chromium unavailable in this environment: ${(e as Error).message?.split('\n')[0]}`);
    process.exit(0);
  }
  try {
    const logs: string[] = [];
    await context.exposeFunction('logBot', (m: string) => logs.push(String(m)));
    await context.addInitScript({ path: BUNDLE });
    await context.addInitScript(TEAMS_CODEC_GUARD_INIT);
    await context.addInitScript(
      `try { window.VexaBrowserUtils && window.VexaBrowserUtils.installRemoteAudioHook && window.VexaBrowserUtils.installRemoteAudioHook({}); } catch (e) {}`,
    );
    const server: Server = createServer((req, res) => {
      const u = new URL(req.url ?? '/', 'http://fixture');
      const json = { 'content-type': 'application/json' };
      if (u.pathname === '/meet') { res.writeHead(200, { 'content-type': 'text/html' }); return res.end(HTML('<iframe id="f" src="/frame"></iframe>')); }
      if (u.pathname === '/frame') { res.writeHead(200, { 'content-type': 'text/html' }); return res.end(HTML('')); }
      if (u.pathname.startsWith('/config/v1/')) { res.writeHead(200, json); return res.end(SATIN); }
      if (u.pathname === '/config/v2/Skype/gz') {
        const body = gzipSync(Buffer.from(SATIN));
        res.writeHead(200, { ...json, 'content-encoding': 'gzip', 'content-length': String(body.length) });
        return res.end(body);
      }
      if (u.pathname === '/api/other') { res.writeHead(200, json); return res.end(SATIN); }
      res.writeHead(404); res.end();
    });
    await new Promise<void>((r) => server.listen(0, '127.0.0.1', () => r()));
    const ORIGIN = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
    servers.push(server);

    await page.goto(`${ORIGIN}/meet`);
    await page.waitForFunction('window.__seen && Object.keys(window.__seen).length > 0', null, { timeout: 10_000 });
    const top: any = await page.evaluate('window.__seen');
    const frame = page.frames().find((f) => f.url().endsWith('/frame'));
    await frame?.waitForFunction('window.__seen && Object.keys(window.__seen).length > 0', null, { timeout: 10_000 });
    const inFrame: any = frame ? await frame.evaluate('window.__seen') : null;

    check('top document: the SATIN config arrives with audioWasmCodec off', top.plain === false && top.multi === false, JSON.stringify(top));
    check('top document: a gzip-encoded config (Request input) is rewritten too', top.gz === false, JSON.stringify(top));
    check('top document: a non-config response is untouched', top.other === true, JSON.stringify(top));
    check('iframe: the guard runs at document start there as well', inFrame?.plain === false && inFrame?.gz === false && inFrame?.other === true, JSON.stringify(inFrame));
    check('the rewrite is logged through logBot with the codec it disabled',
      logs.some((l) => l.startsWith('[TeamsCodec] calling config /config/v1/') && l.includes('SatinFB')), logs.join(' | '));
    const stats: any = await page.evaluate('window.__vexaTeamsCodecGuardStats');
    check('guard counters: 2 configs seen and rewritten in the top document',
      stats?.configsSeen === 2 && stats?.configsRewritten === 2, JSON.stringify(stats));

    // ── the codec watch over a real Opus loopback through the hooked RTCPeerConnection ──
    await page.evaluate(`(async () => {
      const ctx = new AudioContext();
      const osc = ctx.createOscillator(); const dst = ctx.createMediaStreamDestination();
      osc.connect(dst); osc.start();
      const a = new RTCPeerConnection(), b = new RTCPeerConnection();
      a.onicecandidate = (e) => e.candidate && b.addIceCandidate(e.candidate);
      b.onicecandidate = (e) => e.candidate && a.addIceCandidate(e.candidate);
      for (const t of dst.stream.getAudioTracks()) a.addTrack(t, dst.stream);
      await a.setLocalDescription(await a.createOffer()); await b.setRemoteDescription(a.localDescription);
      await b.setLocalDescription(await b.createAnswer()); await a.setRemoteDescription(b.localDescription);
      window.__loop = { a, b, ctx };
    })()`);
    await sleep(3000);
    const observation: any = await page.evaluate(`(async () => {
      const w = window.VexaBrowserUtils.startInboundCodecWatch({ log: (m) => window.logBot(m), delaysMs: [], everyMs: 0 });
      const o = await w.probe(); w.stop(); return o;
    })()`);
    check('codec watch: the loopback reads as audio/opus, decoding',
      observation?.verdict === 'decoding' && observation.codecs.some((c: any) => c.mimeType === 'audio/opus' && c.totalSamplesReceived > 0),
      JSON.stringify(observation));
    check('codec watch: the reading is logged with the guard counters',
      logs.some((l) => l.includes('[TeamsCodec] inbound audio/opus') && l.includes('decoding') && l.includes('2 config(s) seen, 2 rewritten')),
      logs.filter((l) => l.includes('inbound')).join(' | '));
  } finally {
    await context.close().catch(() => {});
    for (const sv of servers) sv.close();
    rmSync(dataDir, { recursive: true, force: true });
  }
  console.log(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ teams-codec-guard boundary: all checks passed');
  process.exit(failed ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
