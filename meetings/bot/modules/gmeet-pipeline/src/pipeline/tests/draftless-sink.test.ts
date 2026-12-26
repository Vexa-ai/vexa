/**
 * Reconfirmation on, and a sink that takes no drafts: every segment is published once, whether its group is
 * reconfirmed or confirmed as it is. A request of 1.75 s or more is the group's reconfirmation; the lane's own
 * windows here are shorter.
 */
import '../../../../../scripts/test-clock.mjs';
import { createGmeetPipeline } from '../../index.js';
import { setLogger } from '../../log.js';
import type { TranscriptSegment } from '../../contracts/transcript-v1.js';

setLogger(() => {});
const SR = 16000;
const FRAME = 4000;                                  // 250 ms
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let failed = 0;
const check = (name: string, ok: boolean, detail = '') => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok || !detail ? '' : ` — ${detail}`}`);
  if (!ok) failed++;
};
const speech = () => Float32Array.from({ length: FRAME }, (_, i) => 0.2 * Math.sin(i / 7) * (1 + 0.5 * Math.sin(i / 900)));

/** Two turns of one speaker, a pause after each; `refuse`: the reconfirmation is refused. */
async function run(refuse: boolean) {
  const out: TranscriptSegment[] = [];
  let reconfirms = 0, turn = 0;
  const pipe = createGmeetPipeline({
    transcribe: async (pcm) => {
      const sec = pcm.length / SR;
      if (sec >= 1.75) { reconfirms++; if (refuse) throw new Error('stt refused'); }
      const text = Array.from({ length: Math.max(3, Math.round(pcm.length / FRAME)) }, () => `word${turn}`).join(' ');
      return { text, language: 'en', duration: sec, segments: [{ start: 0, end: sec, text }] };
    },
    sink: { segment: (s) => { out.push(s); }, finalize: () => {} },
    coverageLogIntervalMs: 0, onsetGapMs: 500, reconfirmSec: 10, reconfirmIdleMs: 300,
    config: { submitInterval: 0.05, minAudioDuration: 0.5, confirmThreshold: 1 },
  });
  let ts = 1_800_000_000_000;
  for (let t = 0; t < 2; t++) {
    turn++;
    for (let i = 0; i < 8; i++) { pipe.feedAudio(0, 'Anna', speech(), ts); ts += 250; await sleep(10); }
    await sleep(1500);
    ts += 2000;
  }
  await pipe.dispose();
  const times = new Map<string, number>();
  for (const s of out) times.set(s.segment_id, (times.get(s.segment_id) ?? 0) + 1);
  const twice = [...times].filter(([, n]) => n > 1).map(([id]) => id);
  const sorted = [...out].sort((a, b) => a.start - b.start);
  const overlapping = sorted.filter((s, i) => i > 0 && s.start < sorted[i - 1].end - 1e-6).map((s) => s.segment_id);
  return { out, reconfirms, twice, overlapping };
}
const show = (out: TranscriptSegment[]) => JSON.stringify(out.map((s) => `${s.segment_id} ${s.start}-${s.end} "${s.text}" ${s.completed}`));

for (const [name, refuse] of [['reconfirmed', false], ['confirmed as it is', true]] as const) {
  const r = await run(refuse);
  check(`${name}: the groups were sent for reconfirmation`, r.reconfirms >= 2, String(r.reconfirms));
  check(`${name}: segments are published`, r.out.length > 0 && r.out.every((s) => s.completed), show(r.out));
  check(`${name}: no segment is published twice`, r.twice.length === 0, show(r.out));
  check(`${name}: no published segments cover the same audio`, r.overlapping.length === 0, show(r.out));
}

console.log(failed === 0 ? '\n✅ draftless-sink: all checks passed' : `\n❌ draftless-sink: ${failed} check(s) failed`);
process.exit(failed === 0 ? 0 : 1);
