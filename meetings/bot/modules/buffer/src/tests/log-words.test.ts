/**
 * The buffer's log holds no speaker's name and no words: a line tells of a speaker by the length of the
 * name and of text by its length. The published text and the speaker's name are untouched.
 *
 * Model-free and timer-free: answers are handed to the buffer by hand.
 * Run: npx tsx src/tests/log-words.test.ts
 */
import { GmeetCompatibleBuffer } from '../gmeet-compatible-buffer.js';
import { publishConfirmed, type Publisher } from '../drafts.js';
import { newSpeakerWindow } from '../speaker-window.js';

let checks = 0;
let failed = 0;
function check(name: string, cond: boolean, detail?: unknown): void {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${JSON.stringify(detail)}`}`);
  if (cond) checks++; else failed++;
}

const NAME = 'Alice Example';
const RENAMED = 'Bobby Sample';
const JUNK = 'carol credit closing line';
const KEPT = 'quarterly figures look strong';
const PRIVATE = /Alice|Example|Bobby|Sample|carol|credit|closing|quarterly|figures|strong/i;
const SID = 'ch-1:1';
const SR = 16_000;
const speech = (seconds: number): Float32Array => {
  const out = new Float32Array(Math.round(seconds * SR));
  for (let i = 0; i < out.length; i++) out[i] = 0.1 * Math.sin(i / 7);
  return out;
};
const seg = (text: string, start: number, end: number) => ({ text, start, end });

// ── The buffer: speaker added and renamed, an invented answer, an invented segment ─────────────
{
  const lines: string[] = [];
  const confirmed: Array<{ name: string; text: string }> = [];
  const buffer = new GmeetCompatibleBuffer({
    logger: (line) => lines.push(line),
    isHallucination: (text) => !text?.trim() || text === JUNK,
    scheduleSubmissions: false,
  });
  buffer.onSegmentConfirmed = (_id, name, text) => confirmed.push({ name, text });
  buffer.onSegmentPending = () => {};

  buffer.addSpeaker(SID, NAME);
  buffer.updateSpeakerName(SID, RENAMED);
  buffer.feedAudio(SID, speech(4), 1_000_000);
  buffer.handleTranscriptionResult(SID, JUNK);
  buffer.handleTranscriptionResult(SID, `${JUNK} ${KEPT}`, 3, [seg(JUNK, 0, 1.5), seg(KEPT, 1.5, 3)]);
  buffer.handleTranscriptionResult(SID, `${JUNK} ${KEPT} today`, 3.5,
    [seg(JUNK, 0, 1.5), seg(KEPT, 1.5, 3), seg('today', 3, 3.5)]);
  buffer.removeAll();

  check('the added speaker is logged by the length of the name',
    lines.some((l) => l.includes(`Added speaker (${NAME.length}-character name)`)), lines);
  check('a rename is logged as two lengths',
    lines.some((l) => l.includes(`Updated speaker name: ${NAME.length} → ${RENAMED.length} characters`)), lines);
  check('an invented answer is logged by its length',
    lines.some((l) => l.includes('Hallucination for') && l.includes(`: ${JUNK.length} characters`)), lines);
  check('an invented segment is logged by its length',
    lines.some((l) => l.includes('Hallucination segment for') && l.includes(`: ${JUNK.length} characters`)), lines);
  check('the kept segment is published with its words and the speaker\'s name',
    confirmed.some((c) => c.text === KEPT && c.name === RENAMED), confirmed);
  check('no line of the log holds a name or a word', !lines.some((l) => PRIVATE.test(l)), lines);
}

// ── Publishing: invented text and an echo of the last confirmed text ──────────────────────────
{
  const lines: string[] = [];
  const published: string[] = [];
  const out: Publisher = {
    confirmed: (_id, _name, text) => published.push(text),
    pending: null,
    isHallucination: (text) => text === JUNK,
    sampleRate: SR,
    now: () => 0,
    log: (line) => lines.push(line),
  };
  const window = newSpeakerWindow(SID, NAME, 0);
  window.lastConfirmedText = KEPT;
  publishConfirmed(window, JUNK, out);
  publishConfirmed(window, KEPT, out);

  check('invented text is not published', published.length === 0, published);
  check('invented text at publishing is logged by its length',
    lines.some((l) => l.includes('Hallucination in emit for') && l.includes(`speaker (${NAME.length}-character name): ${JUNK.length} characters`)), lines);
  check('an echo is logged by its length',
    lines.some((l) => l.includes('Dedup skip for') && l.includes(`: ${KEPT.length} characters (same as last confirmed)`)), lines);
  check('no line of the log holds a name or a word', !lines.some((l) => PRIVATE.test(l)), lines);
}

console.log(`\n${checks} passed, ${failed} failed`);
if (failed) process.exit(1);
