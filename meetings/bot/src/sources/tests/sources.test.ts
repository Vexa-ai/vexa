/**
 * L2: a launch that names a source gets that source or a plain failure, a source's end reaches the orchestrator, and
 * one person's sound is transcribed on every platform. Run: npx tsx src/sources/tests/sources.test.ts
 */
import type { Invocation } from '../../config/index.js';
import type { AlonenessSource, TranscriptSink } from '../../orchestrator/ports.js';
import { createBotPipeline } from '../../transcription/index.js';
import { perChannelLaneConfig, perChannelOnsetGapMs } from '../../transcription/bot-pipeline.js';
import { createSourceEnding } from '../../wiring/source-ending.js';
import { sourceBackend, SOURCES } from '../index.js';
import { unavailableSource } from '../unavailable.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const inv = (platform: Invocation['platform']): Invocation => ({ platform, meetingUrl: null, botName: 'Vexa', redisUrl: 'redis://test' });
const turn = () => new Promise((r) => setTimeout(r, 0));

for (const kind of ['nobody_knows', 'constructor', 'toString']) {
  const verdict = await sourceBackend(inv('zoom'), { kind, grant: { token: 'hidden' } }).join.join(() => { /* */ });
  check(`an unknown source fails and joins nothing (${kind})`,
    JSON.stringify(verdict) === JSON.stringify({ outcome: 'error', reason: `${kind}: source_not_in_this_image` }), JSON.stringify(verdict));
}
{
  const own = unavailableSource('mine', 'x');
  check('a known source makes its own backend', sourceBackend(inv('zoom'), { kind: 'mine' }, { ...SOURCES, mine: () => own }) === own);
}

const silent: AlonenessSource = { onAlone: () => () => { /* */ } };
for (const [why, expected] of [['meeting_ended', 'alone'], ['permission_withdrawn', 'removed'], ['app_stopped', 'removed']] as const) {
  for (const early of [true, false]) {
    const ending = createSourceEnding(), heard: string[] = [];
    if (early) ending.end(why);
    ending.watchRemoval(unavailableSource('s', 'x').join).onRemoval(() => heard.push('removed'));
    ending.watchAloneness(silent).onAlone(() => heard.push('alone'));
    if (!early) ending.end(why);
    ending.end(why);
    await turn();
    check(`${why} ends the meeting once${early ? ', also when it came before anyone listened' : ''}`, heard.join() === expected, heard.join());
  }
}
{
  const ending = createSourceEnding(), heard: string[] = [];
  ending.watchRemoval(unavailableSource('s', 'x').join).onRemoval(() => heard.push('removed'))();
  ending.end('app_stopped');
  await turn();
  check('nobody is told after they stopped listening', heard.length === 0);
}

for (const platform of ['teams', 'jitsi', 'zoom', 'google_meet'] as const) {
  let asked = 0;
  const sink = { publish: async () => { /* */ } } as TranscriptSink;
  const engine = createBotPipeline(inv(platform), sink, {
    sound: 'per_person',
    transcribe: async () => { asked++; return { text: 'hello there', language: 'en', segments: [] } as never; },
  });
  await engine.start();
  for (let i = 0; i < 250; i++) {
    const pcm = Float32Array.from({ length: 320 }, (_, n) => 0.3 * Math.sin((n + i * 320) / 8));
    engine.feedAudio(1, 'Ada', pcm, 1_000_000 + i * 20);
  }
  await engine.stop();
  check(`one person's sound is transcribed on ${platform}`, asked > 0);
}
for (const platform of ['teams', 'jitsi', 'zoom', 'google_meet'] as const) {
  const frames: number[] = [], hints: unknown[] = [];
  const engine = createBotPipeline(inv(platform), { publish: async () => { /* */ } } as TranscriptSink, {
    sound: 'mix',
    transcribe: async () => ({ text: '', language: 'en', segments: [] }) as never,
    createMixedTranscriber: async (cb) => {
      hints.push(!!cb.hintCutsTurns);
      return { feedAudio: (_pcm: Float32Array, tsMs: number) => { frames.push(tsMs); },
        recordHint: (name: string, kind: string) => { hints.push(name, kind); }, dispose: async () => { /* */ } } as never;
    },
  });
  await engine.start();
  engine.feedMixedAudio(new Float32Array(320).fill(0.2), 1000);
  engine.recordHint('Ada', Date.now());
  await engine.stop();
  check(`a mix with hints takes the mixed lane on ${platform}`,
    frames.length === 1 && JSON.stringify(hints) === '[false,"Ada","dom-active"]', JSON.stringify([frames, hints]));
}
const same = (['teams', 'jitsi', 'zoom', 'google_meet'] as const).map((platform) =>
  JSON.stringify([perChannelLaneConfig(platform, undefined, 'per_person'), perChannelOnsetGapMs(platform, 'per_person')]));
check('one timing on every platform, read from the frames\' own stamps',
  new Set(same).size === 1 && same[0].includes('"callbackStampedFrames":true'), same.join(' '));
{
  // Frames with their true starts and the silence left out: the turns end where the voice ended, on every platform.
  const ends: Record<string, string> = {};
  for (const platform of ['teams', 'jitsi', 'zoom', 'google_meet'] as const) {
    const last = new Map<string, number>();
    const sink = { publish: async (s: { segment_id?: string; end?: number }) => { last.set(s.segment_id ?? '', s.end ?? 0); } } as unknown as TranscriptSink;
    const engine = createBotPipeline(inv(platform), sink, {
      sound: 'per_person',
      transcribe: async (pcm: Float32Array) => ({ text: 'one two three', language: 'en', duration: pcm.length / 16000,
        segments: [{ start: 0, end: pcm.length / 16000, text: 'one two three' }] }) as never,
    });
    await engine.start();
    for (let s = 0; s < 8; s++) for (let i = 0; i < 50; i++) {
      engine.feedAudio(1, 'Ada', Float32Array.from({ length: 320 }, (_, n) => 0.3 * Math.sin((n + i * 320) / 8)), 1_000_000 + s * 2000 + i * 20);
    }
    await engine.stop();
    ends[platform] = JSON.stringify([...last.values()].map((e) => Math.round(e)));
  }
  check('a source\'s turns are cut alike on every platform', new Set(Object.values(ends)).size === 1 && ends.teams !== '[]', JSON.stringify(ends));
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nsources: all passed');
