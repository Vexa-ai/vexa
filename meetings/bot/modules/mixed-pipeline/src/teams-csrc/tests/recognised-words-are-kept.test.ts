/**
 * Words that speech-to-text heard right must reach the transcript: a turn with a pause in it, and the
 * sentence that follows a confirmed one.
 */
import { TeamsCsrcGmeetPipeline, type TeamsCsrcTranscriptSegment } from '../index.js';

let failed = 0;
const check = (name: string, condition: boolean, detail = ''): void => {
  console.log(`  ${condition ? '✅' : '❌'} ${name}${condition ? '' : ` — ${detail}`}`);
  if (!condition) failed++;
};

/** Speech in 100 ms frames over [fromMs, toMs), with the source's edges around each stretch. */
const run = async (stretches: Array<[number, number]>, answers: string[], askAtMs: number[]) => {
  let clockMs = 0;
  let asked = 0;
  const rows = new Map<string, TeamsCsrcTranscriptSegment>();
  let refusals = 0;
  const lane = new TeamsCsrcGmeetPipeline({
    buffer: { scheduleSubmissions: false, now: () => clockMs, silenceRmsThreshold: 0 },
    persistTimeoutMs: 600_000,
    onSegment: (row) => { if (row.text.trim()) rows.set(row.segmentId, row); else rows.delete(row.segmentId); },
    onRejectedOwnership: () => { refusals++; },
    transcribe: async () => {
      const text = answers[Math.min(asked++, answers.length - 1)];
      clockMs += 1200; // the answer takes its time
      return { text, language: 'en', duration: 1, segments: [{ text, start: 0, end: 2 } as any] };
    },
  });
  const endMs = Math.max(...stretches.map(([, to]) => to)) + 200;
  for (let t = 0; t < endMs; t += 100) {
    clockMs = Math.max(clockMs, t);
    for (const [from, to] of stretches) {
      if (t === from) lane.recordTransportEvent({ csrc: 7, active: true, tMs: t });
      if (t === to) lane.recordTransportEvent({ csrc: 7, active: false, tMs: t });
    }
    lane.feedMixedAudio(new Float32Array(1600).fill(0.1), t);
    if (askAtMs.includes(t)) await lane.requestTranscription(7, true);
  }
  await lane.dispose();
  return { rows: [...rows.values()], refusals, turns: lane.health().turns };
};

const pause = await run([[1000, 3000], [4400, 7000]], ['before the pause and after it'], []);
check('a 1.4 s pause stays one turn, and its row is published', pause.turns === 1
  && pause.refusals === 0 && pause.rows.some((row) => row.text === 'before the pause and after it'), JSON.stringify(pause));

const leftover = await run([[1000, 5000]], ['first sentence', 'first sentence', 'second sentence'], [3000, 4900]);
const second = leftover.rows.find((row) => row.text === 'second sentence');
check('the sentence after a confirmed one starts when it was spoken, not when the answer came',
  second !== undefined && second.startMs === 2400 && leftover.refusals === 0, JSON.stringify(leftover));

if (failed > 0) process.exit(1);
