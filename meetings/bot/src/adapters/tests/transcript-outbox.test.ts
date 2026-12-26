/**
 * L3 — finished segments and withdrawals survive a Redis that refuses them for a while. OFFLINE, no real redis:
 * the fake client refuses writes while `down`, and `rows` is what the receiver, which keys by segment id, then holds.
 * Run: npx tsx src/adapters/tests/transcript-outbox.test.ts
 */
import { createRedisTranscriptSink, type RedisTranscriptClient } from '../transcript-redis.js';
import type { TranscriptSegment } from '../../config/index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const seg = (id: string, text: string, completed = true, speaker = 'Anna'): TranscriptSegment =>
  ({ segment_id: id, speaker, speaker_key: speaker, text, start: 1, end: 2, language: 'en', completed, source: 'merged' }) as TranscriptSegment;

function world(liveEnvelope: 'segment' | 'speaker-snapshot' = 'segment') {
  const w = { down: false, loseAnswer: false, liveDown: false, writes: 0, rows: new Map<string, string>(), live: [] as any[] };
  const client: RedisTranscriptClient = {
    async xAdd(_key, _id, fields) {
      if (w.down) throw new Error('Socket closed unexpectedly');
      w.writes++;
      const p = JSON.parse(fields.payload!);
      if (p.type === 'transcription') for (const s of p.segments) w.rows.set(s.segment_id, `${s.speaker}: ${s.text}`);
      if (p.type === 'transcript_retract') for (const id of p.segment_ids) w.rows.delete(id);
      if (w.loseAnswer) { w.loseAnswer = false; throw new Error('Socket closed unexpectedly'); }
      return '1-0';
    },
    async publish(_channel, message) { if (w.liveDown) throw new Error('no live'); w.live.push(JSON.parse(message)); return 1; },
  };
  const said: string[] = [];
  const sink = createRedisTranscriptSink({ client, meetingId: 7, liveEnvelope, outbox: { retryMs: 10, maxRetryMs: 20, log: (m) => said.push(m) } });
  return { w, sink, said };
}
const rows = (w: { rows: Map<string, string> }) => JSON.stringify([...w.rows]);
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

{
  const { w, sink, said } = world();
  w.down = true;
  await sink.publish(seg('a', 'one'));
  await sink.publish(seg('b', 'two'));
  check('while Redis refuses, nothing is stored and nothing throws', w.rows.size === 0);
  w.down = false;
  await pause(80);
  check('once it is back both finished segments arrive, in order, by themselves', rows(w) === '[["a","Anna: one"],["b","Anna: two"]]', rows(w));
  check('… and are shown live', w.live.map((m) => m.segment.segment_id).join() === 'a,b', JSON.stringify(w.live));
  check('… the log says so once each way', said.length === 2, JSON.stringify(said));
}
{
  const { w, sink } = world();
  w.down = true;
  const refused = await sink.publish(seg('d', 'dra', false)).then(() => false, () => true);
  w.down = false;
  await pause(50);
  check('a draft is not kept, and its failure is reported', refused && w.rows.size === 0);
}
{
  const { w, sink } = world();
  w.down = true;
  await sink.publish(seg('a', 'one', true, ''));
  w.down = false;
  await sink.publish(seg('a', 'one', true, 'Boris'));
  await pause(50);
  check('a name given meanwhile is not undone by the held text', rows(w) === '[["a","Boris: one"]]', rows(w));
}
{
  const { w, sink } = world();
  w.down = true;
  await sink.publish(seg('a', 'one'));
  w.down = false;
  await sink.retract!(['a']);
  await pause(50);
  check('a segment withdrawn meanwhile does not come back', w.rows.size === 0, rows(w));
}
{
  const { w, sink } = world();
  await sink.publish(seg('p', 'dra', false));
  await sink.publish(seg('q', 'dra', false));
  w.down = true;
  await sink.retract!(['p', 'q']);
  w.down = false;
  await sink.publish(seg('p', 'final'));
  await pause(50);
  check('a held withdrawal removes what it named, but not what was written after it', rows(w) === '[["p","Anna: final"]]', rows(w));
}
{
  const { w, sink } = world();
  w.loseAnswer = true;
  await sink.publish(seg('a', 'one'));
  await pause(50);
  check('a write whose answer was lost is sent again and stored once', w.writes === 2 && rows(w) === '[["a","Anna: one"]]', `${w.writes} ${rows(w)}`);
}
{
  const { w, sink } = world();
  w.liveDown = true;
  await sink.publish(seg('a', 'one'));
  await pause(50);
  check('a live update that fails does not store the segment twice', w.writes === 1, String(w.writes));
}
{
  const { w, sink } = world('speaker-snapshot');
  w.down = true;
  await sink.publish(seg('a', 'one'));
  w.down = false;
  await sink.publish(seg('b', 'next', false));
  await pause(50);
  const last = w.live.at(-1);
  check('shown late, a segment comes with the drafts of that moment', last.confirmed[0].segment_id === 'a' && last.pending.map((s: any) => s.segment_id).join() === 'b', JSON.stringify(last));
}
{
  const { w, sink, said } = world();
  w.down = true;
  await sink.publish(seg('a', 'last words'));
  setTimeout(() => { w.down = false; }, 60);
  await sink.settle!(2000);
  check('the end of the session waits for the last words', rows(w) === '[["a","Anna: last words"]]', rows(w));
  w.down = true;
  await sink.publish(seg('b', 'lost'));
  const from = Date.now();
  await sink.settle!(150);
  check('… but not longer than it may, and says what is owed', Date.now() - from < 600 && said.at(-1)!.startsWith('1 finished write'), JSON.stringify(said.at(-1)));
}

if (failed) { console.error(`\n❌ transcript-outbox (L3): ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ transcript-outbox (L3): finished segments are kept until the stream has taken them.');
process.exit(0);
