/**
 * What one person said is published once, under the source that said it, and words with nothing to hear
 * under them are not published. A phrase only one lane has is never dropped for either reason.
 */
import { heardRow, ownText, timedWords, type HeardRow, type MixLoudness, type Stretch } from '../doubled-words.js';
import { TeamsCsrcGmeetPipeline, type TeamsCsrcTranscriptSegment } from '../index.js';

let failed = 0;
const check = (name: string, condition: boolean, detail: unknown = ''): void => {
  console.log(`  ${condition ? '✅' : '❌'} ${name}${condition ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!condition) failed++;
};

// ── through the pipeline ────────────────────────────────────────────────────────────────────────

/** `text` spoken evenly over [fromMs, toMs), as an answer about audio that starts at `audioMs`. */
const answer = (text: string, fromMs: number, toMs: number, audioMs: number) => {
  const words = text.split(' ');
  const step = (toMs - fromMs) / words.length / 1000;
  const start = (fromMs - audioMs) / 1000;
  return [{ start, end: (toMs - audioMs) / 1000, text, words: words.map((word, i) => ({ word: ` ${word}`, start: start + i * step, end: start + (i + 1) * step })) }];
};

interface Voice { csrc: number; fromMs: number; toMs: number; segments: ReturnType<typeof answer> }

/** Each voice sounds over its stretch; a source's "off" comes 800 ms after its last sound. */
const run = async (voices: Voice[], untilMs: number) => {
  let clockMs = 0;
  const rows = new Map<string, TeamsCsrcTranscriptSegment>();
  const lane = new TeamsCsrcGmeetPipeline({
    buffer: { scheduleSubmissions: false, now: () => clockMs, silenceRmsThreshold: 0 },
    persistTimeoutMs: 600_000,
    onSegment: (row) => { if (row.text.trim()) rows.set(row.segmentId, row); else rows.delete(row.segmentId); },
    transcribe: async (_pcm, _prompt, context) => {
      const { segments } = voices.find((voice) => voice.csrc === context!.csrc)!;
      return { text: segments.map(({ text }) => text).join(' '), language: 'en', duration: 1, segments } as any;
    },
  });
  for (clockMs = 0; clockMs < untilMs; clockMs += 100) {
    for (const { csrc, fromMs, toMs } of voices) {
      if (clockMs === fromMs) lane.recordTransportEvent({ csrc, active: true, tMs: clockMs });
      if (clockMs === toMs + 800) lane.recordTransportEvent({ csrc, active: false, tMs: clockMs });
    }
    const isSpeech = voices.some(({ fromMs, toMs }) => fromMs <= clockMs && clockMs < toMs);
    lane.feedMixedAudio(new Float32Array(1600).fill(isSpeech ? 0.1 : 0), clockMs);
  }
  await lane.dispose();
  return [...rows.values()].map(({ csrc, text }) => `${csrc}: ${text}`).sort();
};

// A lane also gets the 600 ms before its source began.
const handover = await run([
  { csrc: 1, fromMs: 1000, toMs: 5000, segments: answer('we should also check the old water pipe', 1000, 5000, 400) },
  { csrc: 2, fromMs: 5400, toMs: 8000, segments: [...answer('pipe', 4800, 5000, 4800), ...answer('because it was leaking', 5400, 8000, 4800)] },
], 10_000);
check('the end of one turn is not published again at the start of the next',
  handover.join(' / ') === '1: we should also check the old water pipe / 2: because it was leaking', handover);

const scrap = await run([
  { csrc: 1, fromMs: 1000, toMs: 1300, segments: answer('Thank you very much for your support.', 1000, 1900, 400) },
], 4000);
check('a sentence over a scrap of sound is not published', scrap.length === 0, scrap);

// ── the decision itself ─────────────────────────────────────────────────────────────────────────

const loud: MixLoudness = { loudest: () => 0.1, audibleMs: (startMs, endMs) => endMs - startMs };
const heard = (csrc: number, parts: Array<[string, number, number]>, mix = loud): HeardRow => {
  const segments = parts.flatMap(([text, fromMs, toMs]) => answer(text, fromMs, toMs, 0));
  const row = { csrc, sourceKey: `csrc-${csrc}:1`, segmentId: String(csrc), text: parts.map(([text]) => text).join(' '),
    startMs: parts[0][1], endMs: parts.at(-1)![2], completed: true };
  return heardRow(row, [timedWords(segments, (ms) => ms)], mix);
};
const marks = (bySource: Record<number, Stretch[]>) => (csrc: number): Stretch[] => bySource[csrc] ?? [];

{
  const first = heard(1, [['we need a bigger trailer for the boxes.', 1000, 5000]]);
  const second = heard(2, [['trailer for the boxes.', 3000, 5000], ['My brother has one.', 5200, 7000]]);
  const sounding = marks({ 1: [{ startMs: 1000, endMs: 5000 }], 2: [{ startMs: 3000, endMs: 7000 }] });
  check('both sounding: a phrase stays with the lane that heard its sentence begin',
    ownText(first, [second], sounding) === 'we need a bigger trailer for the boxes.'
    && ownText(second, [first], sounding) === 'My brother has one.',
    [ownText(first, [second], sounding), ownText(second, [first], sounding)]);
}
{
  const first = heard(1, [['call the landlord tomorrow morning.', 3000, 5000]]);
  const second = heard(2, [['call the landlord tomorrow morning.', 3000, 5000]]);
  const sounding = marks({ 1: [{ startMs: 500, endMs: 9000 }], 2: [{ startMs: 2900, endMs: 5100 }] });
  check('both sounding, the same sentence: it goes to the source that began with it, once',
    ownText(first, [second], sounding) === '' && ownText(second, [first], sounding) === 'call the landlord tomorrow morning.');
}
{
  const first = heard(1, [['who will talk to the landlord tomorrow morning?', 1000, 5000]]);
  const second = heard(2, [['I will call the landlord tomorrow morning.', 2600, 5000]]);
  const sounding = marks({ 1: [{ startMs: 1000, endMs: 5200 }], 2: [{ startMs: 2600, endMs: 5000 }] });
  check('a sentence its own source began keeps its beginning when its end is on the other lane',
    ownText(second, [first], sounding).startsWith('I will call'), ownText(second, [first], sounding));
}
{
  const both = 'people for the heavy work. We should also check the water pipe.';
  const first = heard(1, [['we need a few more', 1000, 2500], [both, 2500, 6000]]);
  const second = heard(2, [[both, 2500, 6000]]);
  const sounding = marks({ 1: [{ startMs: 1000, endMs: 4500 }, { startMs: 5000, endMs: 6000 }], 2: [{ startMs: 3900, endMs: 9000 }] });
  check('two sentences both lanes have are decided one by one',
    !ownText(first, [second], sounding).includes('We should') && ownText(second, [first], sounding).endsWith('We should also check the water pipe.'),
    JSON.stringify([ownText(first, [second], sounding), ownText(second, [first], sounding)]));
}
{
  const first = heard(1, [['the numbers are finally here', 1000, 5000]]);
  const second = heard(2, [['let me send you a report', 3000, 4900]]);
  const sounding = marks({ 1: [{ startMs: 1000, endMs: 5000 }], 2: [{ startMs: 5400, endMs: 8000 }] });
  check('a sentence no other lane has is kept, even outside its source\'s marks',
    ownText(second, [first], sounding) === 'let me send you a report');
  check('and so is one with no other lane at all', ownText(second, [], sounding) === 'let me send you a report');
}
{
  const quiet: MixLoudness = { loudest: (startMs) => (startMs > 4000 ? 0.001 : 0.1), audibleMs: (startMs, endMs) => endMs - startMs };
  const row = heard(1, [['Check the pipe.', 1000, 3000], ['Bye.', 5000, 6000]], quiet);
  check('a word over near silence is left out', ownText(row, [], marks({ 1: [{ startMs: 1000, endMs: 6000 }] })) === 'Check the pipe.');
  const unknown: MixLoudness = { loudest: () => undefined, audibleMs: () => undefined };
  const kept = heard(1, [['Bye.', 5000, 6000]], unknown);
  check('a word whose sound is no longer known is kept', ownText(kept, [], marks({ 1: [{ startMs: 1000, endMs: 6000 }] })) === 'Bye.');
}
{
  const segments = [{ start: 0, end: 2, text: ' 4,000 on travel', words: [
    { word: ' 4', start: 0, end: 0.4 }, { word: ',000', start: 0.4, end: 0.8 }, { word: ' on', start: 0.8, end: 1 }, { word: ' travel', start: 1, end: 2 }] }];
  const row = { csrc: 1, sourceKey: 'csrc-1:1', segmentId: '1', text: '4,000 on travel', startMs: 0, endMs: 2000, completed: true };
  const { words } = heardRow(row, [timedWords(segments as any, (ms) => ms)], loud);
  check('a word the service split is placed whole', words.length === 3 && words[0]?.startMs === 0 && words[0]?.endMs === 800, words);
}

if (failed > 0) process.exit(1);
