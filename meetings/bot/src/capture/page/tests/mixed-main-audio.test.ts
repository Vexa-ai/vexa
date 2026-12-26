/**
 * Which streams the Teams mix is built from, over time: the page's startMixedCapture driven on stub audio
 * nodes, with the selector and the silence verdict of the bundle the bot injects.
 *
 *   1. a quiet room does not give the mix up: nobody spoke anywhere, so the mix stays the one stream
 *   2. a mix given up because another track spoke is taken back, alone, once it is heard
 *   3. a track captured while the mix was absent is let go when the mix arrives
 *
 * Needs dist/browser-utils.global.js (pnpm run build).
 *
 * Run: npx tsx src/capture/page/tests/mixed-main-audio.test.ts
 */
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { runInThisContext } from 'node:vm';
import { startMixedCapture } from '../mixed.js';

const BUNDLE = join(dirname(fileURLToPath(import.meta.url)), '../../../../dist/browser-utils.global.js');
if (!existsSync(BUNDLE)) { console.error(`no bundle at ${BUNDLE}: run pnpm run build first`); process.exit(1); }

const g = globalThis as any;
const realNow = Date.now;
runInThisContext(readFileSync(BUNDLE, 'utf8'));
const bundle = g.VexaBrowserUtils;

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

/** A fresh page: stub audio graph, clock and rescan timer. Returns what the test drives and reads. */
function page() {
  for (const key of Object.keys(g)) if (key.startsWith('__vexa')) delete g[key];
  let now = 1_000_000;
  Date.now = () => now;
  const level = new Map<string, number>();
  const nodes: Array<{ id: string; to: Set<unknown> }> = [];
  const analysers: Array<{ id?: string }> = [];
  let dest: unknown;
  class Ctx {
    sampleRate = 16000;
    state = 'running';
    resume() { return Promise.resolve(); }
    createMediaStreamDestination() { return (dest = { stream: {} }); }
    createAnalyser() {
      const a: any = { fftSize: 2048, analyser: true, getFloatTimeDomainData: (buf: Float32Array) => buf.fill(level.get(a.id) ?? 0) };
      analysers.push(a);
      return a;
    }
    createMediaStreamSource(s: { id: string }) {
      const node = {
        id: s.id, to: new Set<unknown>(),
        connect(target: any) { if (target?.analyser) target.id = s.id; this.to.add(target); },
        disconnect() { this.to.clear(); },
      };
      nodes.push(node);
      return node;
    }
  }
  let onPcm: ((pcm: Float32Array, tsMs?: number) => void) | undefined;
  let rescan: (() => void) | undefined;
  g.setInterval = (fn: () => void) => { rescan = fn; return 1; };
  g.VexaBrowserUtils = {
    selectTeamsMixStreams: bundle.selectTeamsMixStreams,
    mainAudioProvedSilent: bundle.mainAudioProvedSilent,
    newCaptureContext: () => new Ctx(),
    createMixedAudioCapture: (_stream: unknown, cb: typeof onPcm) => { onPcm = cb; return { start() {}, stop() {} }; },
  };
  g.__vexaRemoteAudioReady = async () => {};
  g.__vexaPerSpeakerAudioData = () => {};
  g.__vexaCapturedRemoteAudioStreams = [];
  const stream = (id: string, trackId: string) => ({ id, getAudioTracks: () => [{ id: trackId, readyState: 'live', muted: false }] });
  const settle = () => new Promise((r) => setImmediate(r));
  return {
    level,
    add(id: string, trackId: string) { g.__vexaCapturedRemoteAudioStreams.push(stream(id, trackId)); },
    remove(id: string) {
      const list = g.__vexaCapturedRemoteAudioStreams as Array<{ id: string }>;
      list.splice(list.findIndex((s) => s.id === id), 1);
    },
    /** Stream ids that still feed a probe. */
    probed: () => nodes.filter((n) => [...n.to].some((t: any) => t?.analyser)).map((n) => n.id).sort().join(','),
    start() { startMixedCapture({ isTeams: true, mainAudioGraceMs: 15_000, mainAudioSilenceMs: 20_000, mainAudioEnergyRms: 0.006 }); },
    /** Let `ms` pass in rescans of 2 s, the mix carrying `mixRms` all along. */
    async run(ms: number, mixRms = 0) {
      for (let t = 0; t < ms; t += 2000) {
        await settle();
        onPcm?.(new Float32Array(4096).fill(mixRms), now);
        now += 2000;
        rescan?.();
      }
      await settle();
    },
    connected: () => nodes.filter((n) => n.to.has(dest)).map((n) => n.id).sort().join(','),
  };
}

// ── 1. Nobody has spoken yet: the mix stays the one stream. ──
{
  const p = page();
  p.add('mix', 'mainAudio-1');
  p.add('copy', 'dominantSpeaker-2');
  p.start();
  await p.run(26_000);
  check('a mix silent for 26 s in a silent room is still captured alone', p.connected() === 'mix', p.connected());
}

// ── 2. Another track spoke while the mix stayed silent: given up, then taken back once it speaks. ──
{
  const p = page();
  p.add('mix', 'mainAudio-1');
  p.add('copy', 'dominantSpeaker-2');
  p.level.set('copy', 0.05);
  p.start();
  await p.run(24_000);
  check('a silent mix beside a track that speaks is given up for every track', p.connected() === 'copy,mix', p.connected());
  p.level.set('mix', 0.05);
  await p.run(4_000, 0.05);
  check('once the mix speaks it is captured alone again', p.connected() === 'mix', p.connected());
}

// ── 3. A late mix: what was captured while it was absent is let go. ──
{
  const p = page();
  p.add('copy', 'dominantSpeaker-2');
  p.start();
  await p.run(18_000, 0.05);
  check('with no mix past the grace window every track is captured', p.connected() === 'copy', p.connected());
  p.add('mix', 'mainAudio-1');
  await p.run(4_000, 0.05);
  check('a mix that arrives late leaves one stream connected', p.connected() === 'mix', p.connected());
}

// ── 4. A late mix that is silent: once the copies are let go, it is judged on its own sound and given up again. ──
{
  const p = page();
  p.add('copy', 'dominantSpeaker-2');
  p.level.set('copy', 0.05);
  p.start();
  await p.run(18_000, 0.05);
  p.add('mix', 'mainAudio-1');
  await p.run(4_000);
  check('a late mix is captured alone at first', p.connected() === 'mix', p.connected());
  await p.run(24_000);
  check('a late mix that stays silent while another track speaks is given up again', p.connected() === 'copy,mix', p.connected());
}

// ── 5. A mix taken back after one loud moment, then silent again: given up again. ──
{
  const p = page();
  p.add('mix', 'mainAudio-1');
  p.add('copy', 'dominantSpeaker-2');
  p.level.set('copy', 0.05);
  p.start();
  await p.run(24_000);
  check('a silent mix beside a track that speaks is given up', p.connected() === 'copy,mix', p.connected());
  p.level.set('mix', 0.05);
  await p.run(2_000, 0.05);
  p.level.set('mix', 0);
  check('the mix is taken back after one loud moment', p.connected() === 'mix', p.connected());
  await p.run(24_000);
  check('… and given up again when it stays silent while another track speaks', p.connected() === 'copy,mix', p.connected());
}

// ── 6. A stream that leaves the call takes its probe with it. ──
{
  const p = page();
  p.add('mix', 'mainAudio-1');
  p.add('copy', 'dominantSpeaker-2');
  p.add('guest', 'dominantSpeaker-3');
  p.start();
  await p.run(4_000);
  check('each stream left out of the mix is probed', p.probed() === 'copy,guest', p.probed());
  p.remove('guest');
  await p.run(2_000);
  check('the probe of a stream that left is let go', p.probed() === 'copy', p.probed());
}

Date.now = realNow;
if (failed) { console.error(`\n❌ mixed-main-audio: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ mixed-main-audio: all checks passed');
process.exit(0);
