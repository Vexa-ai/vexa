/**
 * Speech-to-text answers more slowly than people talk. The end of every turn is still published, and what is
 * unanswered when the host stops waiting is recorded as missing.
 */
import '../../../../../scripts/test-clock.mjs';
import { TeamsCsrcGmeetPipeline, type TeamsCsrcTranscriptSegment } from '../pipeline.js';

let failed = 0;
const check = (name: string, condition: boolean, detail = ''): void => {
  console.log(`  ${condition ? '✅' : '❌'} ${name}${condition ? '' : ` — ${detail}`}`);
  if (!condition) failed++;
};
const FRAME_MS = 500, SR = 16_000;

/** One word a second. An answer holds a word for each second it was sent. */
function open() {
  let now = 0;
  const rows = new Map<string, TeamsCsrcTranscriptSegment>();
  const waiting: (() => void)[] = [];
  const pipeline = new TeamsCsrcGmeetPipeline({
    lookbackMs: 0, flickerHoldMs: 0, onsetGapMs: 1000,
    buffer: { scheduleSubmissions: false, now: () => now },
    onSegment: (s) => { if (s.text) rows.set(s.segmentId, s); else rows.delete(s.segmentId); },
    transcribe: (pcm) => new Promise((resolve) => {
      const seconds = Math.floor(pcm.length / SR);
      const text = Array.from({ length: seconds }, (_, i) => `word${i + 1}`).join(' ');
      waiting.push(() => resolve({ text, language: 'en', duration: seconds, segments: [{ text, start: 0, end: seconds } as never] }));
    }),
  });
  const speak = (fromMs: number, toMs: number) => {
    for (let t = fromMs; t < toMs; t += FRAME_MS) { now = t; pipeline.feedMixedAudio(new Float32Array(SR * FRAME_MS / 1000).fill(0.1), t); }
  };
  const answer = async () => { waiting.shift()?.(); await new Promise((r) => setTimeout(r, 5)); };
  const text = () => [...rows.values()].filter((r) => r.completed).sort((a, b) => a.startMs - b.startMs).map((r) => r.text).join(' | ');
  return { pipeline, speak, answer, text, waiting };
}

{
  const { pipeline, speak, answer, text, waiting } = open();
  pipeline.recordTransportEvent({ csrc: 201, active: true, tMs: 0 });
  speak(0, 3000);
  void pipeline.requestTranscription(201, true);
  await answer();
  speak(3000, 6000);
  void pipeline.requestTranscription(201, true);   // not answered before the meeting ends
  const ended = pipeline.dispose();
  await new Promise((r) => setTimeout(r, 5));
  while (waiting.length) await answer();
  await ended;
  check('the end of the last turn is published when its answer comes after the meeting ended', text() === 'word1 word2 word3 word4 word5 word6', text());
  check('nothing is recorded as missing', pipeline.missingRanges().length === 0, JSON.stringify(pipeline.missingRanges()));
}
{
  const { pipeline, speak, answer, waiting } = open();
  for (const [i, csrc] of [201, 202, 203].entries()) {
    pipeline.recordTransportEvent({ csrc, active: true, tMs: i * 3000 });
    speak(i * 3000, (i + 1) * 3000);
    pipeline.recordTransportEvent({ csrc, active: false, tMs: (i + 1) * 3000 });
  }
  const ended = pipeline.dispose();
  await new Promise((r) => setTimeout(r, 5));
  check('at the end every open turn is asked for at once', waiting.length === 3, String(waiting.length));
  while (waiting.length) await answer();
  await ended;
}
{
  const { pipeline, speak } = open();
  pipeline.recordTransportEvent({ csrc: 201, active: true, tMs: 0 });
  speak(0, 4000);
  void pipeline.requestTranscription(201, true);
  void pipeline.dispose();
  await new Promise((r) => setTimeout(r, 5));
  pipeline.abandon('stopped');
  pipeline.abandon('stopped again');
  const missing = pipeline.missingRanges();
  check('speech unanswered when the host stops waiting is recorded once',
    missing.length === 1 && missing[0].startMs === 0 && missing[0].endMs === 4000 && missing[0].reason === 'stopped', JSON.stringify(missing));
}

if (failed) { console.error(`\n❌ slow-answers: ${failed} check(s) failed`); process.exit(1); }
console.log('✅ slow-answers');
process.exit(0);
