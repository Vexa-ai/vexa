/** What a refusal leaves of the lane. Run: npx tsx src/refusal/tests/lane-that-forgets.test.ts */
import { createGmeetBotPipeline } from '../../transcription/lanes/per-channel.js';
import type { BotPipeline } from '../../transcription/index.js';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import { transcribeUntilRefused } from '../after-refusal.js';
import { createRefusalGate } from '../gate.js';
import { laneThatForgets } from '../lane-that-forgets.js';
import { createOnePersonFilter as filter } from '../leave-one-out.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};
const seg = (id: string, completed: boolean) => ({ segment_id: id, completed, text: id } as never);

{
  const gate = createRefusalGate({ onePersonAtATime: { filter } });
  gate.shown({ tMs: Date.now(), lit: [], unnamed: 0, tiles: ['Bo', 'Cy'] });
  const out: string[] = [], fed: string[] = [], sinks: TranscriptSink[] = [], alive: (() => boolean)[] = [];
  const sink: TranscriptSink = { publish: async (s) => { out.push(s.segment_id); }, retract: async (ids) => { out.push(`-${ids.join('+')}`); } };
  const lane = laneThatForgets((own, on) => {
    const n = sinks.push(own); alive.push(on);
    return {
      start: async () => {}, stop: async () => { await own.publish(seg(`last words of ${n}`, true)); },
      feedAudio: (_c: number, name?: string) => { fed.push(`${n}:${name}`); }, feedMixedAudio: () => {}, recordHint: () => {},
      missingRanges: () => [{ n, speakerName: ['Bo', 'Ada', 'cy'][n - 1] }],
    } as unknown as BotPipeline;
  }, sink, gate, (e) => { throw e; });
  await lane.start();
  await sinks[0].publish(seg('a', false));
  await sinks[0].publish(seg('b', false));
  await sinks[0].publish(seg('a', true));
  gate.refuse('Bo');
  check('what was unfinished is withdrawn, what was finished stays', out.join() === 'a,b,a,-b', out.join());
  check('the old lane may send no more, the new one may', !alive[0]() && alive[1]());
  lane.feedAudio(0, 'Ada', new Float32Array(1), 1);
  check('sound goes to a new lane', fed.join() === '2:Ada', fed.join());
  await sinks[0].publish(seg('late', true));
  check('the old lane publishes nothing more', !out.includes('late') && !out.includes('last words of 1'));
  gate.refuse('Cy');
  await lane.stop();
  check('the next refusal does the same', sinks.length === 3 && !alive[1]() && out.at(-1) === 'last words of 3', out.join());
  check('what no lane transcribed is still reported, without the name of who refused',
    JSON.stringify(lane.missingRanges?.()) === '[{"n":1,"speakerName":""},{"n":2,"speakerName":"Ada"},{"n":3,"speakerName":""}]', JSON.stringify(lane.missingRanges?.()));
}
{
  // The real lane: speech it holds from before the refusal is neither sent nor published, and later speech is.
  const gate = createRefusalGate({ onePersonAtATime: { filter } });
  gate.shown({ tMs: Date.now(), lit: [], unnamed: 0, tiles: ['Bo'] });
  const sent: number[] = [], published: string[] = [];
  const sink = { publish: async (s: { speaker: string }) => { published.push(s.speaker); }, retract: async () => {} } as unknown as TranscriptSink;
  const lane = laneThatForgets((own, on) => createGmeetBotPipeline(
    transcribeUntilRefused(async (pcm) => {
      sent.push(pcm.length);
      return { text: 'some words here', language: 'en', duration: 1, segments: [] };
    }, gate, () => !on()), own,
  ), sink, gate, (e) => { throw e; });
  await lane.start();
  const speech = Float32Array.from({ length: 1600 }, (_, i) => 0.3 * Math.sin(i / 5));
  for (let i = 0; i < 12; i++) lane.feedAudio(0, 'Bo', speech, 1_700_000_000_000 + i * 100);
  const before = sent.length;
  gate.refuse('Bo');
  for (let i = 0; i < 30; i++) lane.feedAudio(0, 'Ada', speech, 1_700_000_010_000 + i * 100);
  await lane.stop();
  check('the lane held speech when the refusal came', before === 0, `sent ${before}`);
  check('only what came after it is sent, and never more than that', sent.length > 0 && Math.max(...sent) <= 30 * 1600, JSON.stringify(sent));
  check('and published', published.length > 0 && published.every((n) => n === 'Ada'), published.join());
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nlane that forgets: all passed');
