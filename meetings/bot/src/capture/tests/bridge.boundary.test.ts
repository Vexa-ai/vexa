/**
 * L3 boundary — Teams speaker hints cross the page→Node boundary (#498 C4).
 *
 * Launches the REAL bridge wiring end-to-end, no meeting and no display:
 *   1. asserts the built browser bundle (dist/browser-utils.global.js) exposes
 *      createTeamsSpeakers (the regression that shipped seg_N: the brick missing
 *      from the bundle);
 *   2. headless Chromium (the same launchPersistentBrowser the bot uses) loads a
 *      static fixture page with a Teams-shaped DOM — a participant tile carrying
 *      the voice-level-stream-outline signal — plus a 1:1-layout tile WITHOUT the
 *      outline (the #481 two-party class: no signal ⇒ no hint, never a wrong one);
 *   3. startCaptureBridge (the real function) wires the page; the fixture toggles
 *      the vdi-frame-occlusion speaking signal; the test asserts the hints arrive
 *      Node-side with the participant's NAME, epoch tMs, and start/end order.
 *
 * Where headless Chromium cannot launch (no playwright browser in the env) the test
 * SKIPS LOUDLY with exit 0 — the same green-or-skip shape as gate:stack.
 * Run: npx tsx src/capture/tests/bridge.boundary.test.ts
 */
import { execSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { launchPersistentBrowser, type BrowserContext } from '@vexa/remote-browser';
import { startCaptureBridge } from '../bridge.js';
import { createRefusalGate } from '../../refusal/gate.js';
import { isBotOnlyRoster, type RosterScan } from '../../orchestrator/aloneness/roster.js';
import type { BotPipeline, HintCounters } from '../../transcription/lane.js';
import type { Invocation } from '../../config/index.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const BOT_DIR = join(HERE, '../../..');
const BUNDLE = join(BOT_DIR, 'dist', 'browser-utils.global.js');

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

const FIXTURE = `<!doctype html><html><body>
  <div data-tid="participant-tile" id="alice-tile">
    <span title="Alice Fixture">Alice Fixture</span>
    <div data-tid="voice-level-stream-outline" id="alice-outline"></div>
  </div>
  <!-- #481 two-party (1:1) layout class: the outline indicator never renders.
       The watcher must emit NO hint for this tile (no signal ⇒ silence, not a guess). -->
  <div data-tid="participant-tile" id="bob-tile">
    <span title="Bob OneToOne">Bob OneToOne</span>
  </div>
</body></html>`;

async function main(): Promise<void> {
  // ── 1) the bundle carries the Teams brick (the shipped regression) ──
  if (!existsSync(BUNDLE)) execSync('node build-browser-utils.mjs', { cwd: BOT_DIR, stdio: 'inherit' });
  const bundleHasTeams = execSync(`grep -c createTeamsSpeakers ${JSON.stringify(BUNDLE)} || true`).toString().trim() !== '0';
  check('browser bundle exposes createTeamsSpeakers', bundleHasTeams);

  // ── 2) headless browser (green-or-skip where chromium is absent) ──
  const dataDir = mkdtempSync(join(tmpdir(), 'vexa-boundary-'));
  let context: BrowserContext;
  let page;
  try {
    ({ context, page } = await launchPersistentBrowser({ dataDir, args: ['--no-sandbox', '--mute-audio'], headless: true }));
  } catch (e) {
    console.log(`  ⚠️ SKIP — headless Chromium unavailable in this environment: ${(e as Error).message?.split('\n')[0]}`);
    process.exit(0);
  }
  try {
    await context.addInitScript({ path: BUNDLE });
    const pageLogs: string[] = [];
    await context.exposeFunction('logBot', (m: string) => pageLogs.push(String(m)));

    // The REAL bridge over a stub pipeline capturing what crosses the boundary.
    const hints: { name: string; tMs: number; isEnd?: boolean }[] = [];
    const hintCounters: HintCounters = { received: 0, matched: 0, missed: 0 };
    const pipeline: BotPipeline = {
      async start() { /* stub */ }, async stop() { /* stub */ },
      feedAudio() { /* stub */ }, feedMixedAudio() { /* stub */ },
      recordHint(name, tMs, isEnd) { hintCounters.received++; hints.push({ name, tMs, isEnd }); },
      hintCounters,
    };
    const inv: Invocation = {
      platform: 'teams', meetingUrl: 'https://teams.fixture.test/m', botName: 'Vexa',
      redisUrl: 'redis://localhost:6379', transcribeEnabled: false,
    };
    await page.setContent(FIXTURE);
    // setContent does not re-run context init scripts in this launch shape, so load the
    // SAME prebuilt bundle into the fixture document directly (identical bytes to what
    // addInitScript injects on a real navigation).
    await page.addScriptTag({ path: BUNDLE });
    // tsx transpiles this test with esbuild keepNames, whose `__name` helper leaks into
    // page.evaluate-serialized functions; shim it page-side so the REAL bridge code
    // (which ships helper-free via tsc) runs unmodified under the test runner.
    await page.evaluate('globalThis.__name = globalThis.__name || ((t, v) => t);');
    let readyCalls = 0;
    let unavailableCalls = 0;
    const rosterScans: RosterScan[] = [];
    let othersSpeaking = 0;
    const activity = {
      ready() { readyCalls++; },
      unavailable() { unavailableCalls++; },
      observeRemoteEnergy() { /* unused — empty-room latch must not need energy */ },
      observeRosterScan(scan: RosterScan) { rosterScans.push(scan); },
      observeOtherSpeaking() { othersSpeaking++; },
      snapshot() { return { available: readyCalls > 0 }; },
    };
    const stop = await startCaptureBridge(page, inv, pipeline, createRefusalGate(), undefined, undefined, activity);

    // #866 — mixed lane (Teams here) must latch ready when the mix destination exists, even with
    // ZERO remote audio frames. Waiting on the first gated PCM frame made empty-room left_alone
    // unreachable on Zoom/Teams/Jitsi.
    await sleep(200);
    check('mixed lane latches remote-audio ready without any PCM frames (#866)', readyCalls === 1,
      `readyCalls=${readyCalls}`);

    // Fixture drives the speaking signal: occlusion class ON (start) → OFF (end).
    await sleep(400);   // observer attach + initial silent state past the 200ms hysteresis
    await page.evaluate(`document.getElementById('alice-outline').classList.add('vdi-frame-occlusion')`);
    await sleep(900);   // 200ms hysteresis + 300ms debounce + margin
    await page.evaluate(`document.getElementById('alice-outline').classList.remove('vdi-frame-occlusion')`);
    await sleep(900);
    // Everyone leaves: one surface without a name is all the page still shows. Two 5 s rescans, so an
    // unchanged room is seen to be reported again.
    await page.evaluate(`document.body.innerHTML = '<div data-tid="participant-tile"></div>'`);
    await sleep(10_500);
    await stop();
    check('teardown reports unavailable (fail-closed; no spurious alone after stop) (#866 A4)',
      unavailableCalls >= 1, `unavailableCalls=${unavailableCalls}`);

    // ── 3) the assertions: hints crossed with name, epoch clock, order ──
    check('page-side watcher started (hop 1 visible in page logs)', pageLogs.some((l) => l.includes('[TeamsSpeakers]')), JSON.stringify(pageLogs.slice(0, 3)));
    const alice = hints.filter((h) => h.name === 'Alice Fixture');
    check('speaker hints crossed the boundary for the outlined tile', alice.length >= 2, JSON.stringify(hints));
    // The watcher reports the tile's initial silent state first (an END-shaped hint),
    // then the scripted transitions: START on occlusion, END on its removal — in order.
    const firstStart = alice.findIndex((h) => h.isEnd === false);
    check('a START hint (isEnd=false) crossed for the speaking transition', firstStart >= 0, JSON.stringify(alice));
    check('an END hint follows the START (transition order intact)', firstStart >= 0 && alice.slice(firstStart + 1).some((h) => h.isEnd === true), JSON.stringify(alice));
    check('hint tMs is epoch ms (same clock domain as audio)', alice.every((h) => Math.abs(h.tMs - Date.now()) < 60_000), JSON.stringify(alice.map((h) => h.tMs)));
    check('bot self-name and the signal-less 1:1 tile emit NO hints',
      !hints.some((h) => h.name.includes('Vexa') || h.name === 'Bob OneToOne'), JSON.stringify(hints));
    check('pipeline-received counter moved with the arrivals', hintCounters.received === hints.length && hintCounters.received > 0, JSON.stringify(hintCounters));
    check('roster scans crossed with both participants counted',
      rosterScans[0]?.participants === 2 && rosterScans[0]?.named === 2, JSON.stringify(rosterScans));
    check('an emptied room crosses as the bot alone, on every scan and not only on change',
      rosterScans.filter(isBotOnlyRoster).length >= 2, JSON.stringify(rosterScans));

    check('a voice mark crosses as somebody else speaking; its end, and a tile that never lights, do not',
      othersSpeaking > 0 && othersSpeaking === hints.filter((h) => !h.isEnd).length, String(othersSpeaking));
    check('the scan says on how many of the others speech could be seen', rosterScans[0]?.observable === 1, JSON.stringify(rosterScans[0]));

    // ── 4) the per-track lane (Zoom) reports ready in an empty room too, and zero streams ──
    const zoomPage = await context.newPage();
    await zoomPage.setContent('<!doctype html><html><body></body></html>');
    await zoomPage.addScriptTag({ path: BUNDLE });
    await zoomPage.evaluate('globalThis.__name = globalThis.__name || ((t, v) => t);');
    let zoomReady = 0;
    const presence: number[] = [];
    const stopZoom = await startCaptureBridge(zoomPage, { ...inv, platform: 'zoom' }, pipeline, createRefusalGate(), undefined, undefined, {
      ready() { zoomReady++; }, unavailable() { /* unused */ }, observeRemoteEnergy() { /* unused */ },
      observeStreamPresence(n) { presence.push(n); },
      snapshot() { return { available: zoomReady > 0 }; },
    });
    await sleep(200);
    check('per-track lane reports ready once with no remote track (#866)', zoomReady === 1, `zoomReady=${zoomReady}`);
    check('per-track lane reports zero connected streams in an empty room', presence.length > 0 && presence.every((n) => n === 0), JSON.stringify(presence));
    await stopZoom();
  } finally {
    await context.close().catch(() => { /* best-effort */ });
    rmSync(dataDir, { recursive: true, force: true });
  }

  console.log(failed === 0 ? '\n✅ capture-bridge boundary: all green' : `\n❌ capture-bridge boundary: ${failed} failure(s)`);
  process.exit(failed === 0 ? 0 : 1);
}

main().catch((e) => { console.error('❌ FAIL —', e?.stack || e); process.exit(1); });
