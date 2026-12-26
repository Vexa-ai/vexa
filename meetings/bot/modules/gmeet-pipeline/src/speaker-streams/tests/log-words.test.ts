/**
 * The speaker streams' log holds no speaker's name and no words: a line tells of a speaker by the length
 * of the name and of text by its length. The published text and the speaker's name are untouched.
 *
 * Model-free and timer-free: requests go out through the manager's own submit path and are answered by
 * hand. The invented phrase is added through the filter's own extra-phrase setting.
 * Run: npx tsx src/speaker-streams/tests/log-words.test.ts
 */
import { SpeakerStreamManager } from '../manager.js';
import { setLogger } from '../../log.js';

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
process.env.VEXA_HALLUCINATION_EXTRA = JSON.stringify([JUNK]);

const all: string[] = [];
setLogger((line) => { all.push(line); });
const lines = (): string[] => all.filter((l) => l.startsWith('[SpeakerStreams]'));

const SR = 16000, FRAME = 4096, FRAME_MS = (FRAME / SR) * 1000;
const speech = (): Float32Array => { const f = new Float32Array(FRAME); for (let i = 0; i < FRAME; i++) f[i] = 0.1 * Math.sin(i / 7); return f; };
const seg = (text: string, start: number, end: number) => ({ text, start, end });

const mgr = new SpeakerStreamManager();
const confirmed: Array<{ name: string; text: string }> = [];
mgr.onSegmentReady = () => {};
mgr.onSegmentPending = () => {};
mgr.onSegmentConfirmed = (_id, name, text) => { confirmed.push({ name, text }); };
const submit = (sid: string) => (mgr as unknown as { trySubmit(id: string): Promise<void> }).trySubmit(sid);
let t = 1_800_000_000_000;
const feed = (sid: string, n: number) => { for (let k = 0; k < n; k++) { mgr.feedAudio(sid, speech(), t); t += FRAME_MS; } };

const SID = 'ch-2:1';
mgr.addSpeaker(SID, NAME);
mgr.updateSpeakerName(SID, RENAMED);

// An answer that is wholly invented.
feed(SID, 8);
await submit(SID);
mgr.handleTranscriptionResult(SID, JUNK, 2.0, [seg(JUNK, 0, 2.0)], 'en');

// Two answers that agree on their first segments: the invented first segment is dropped, the next kept.
feed(SID, 4);
await submit(SID);
mgr.handleTranscriptionResult(SID, `${JUNK} ${KEPT}`, 3.0, [seg(JUNK, 0, 1.5), seg(KEPT, 1.5, 3.0)], 'en');
feed(SID, 2);
await submit(SID);
mgr.handleTranscriptionResult(SID, `${JUNK} ${KEPT} today`, 3.5,
  [seg(JUNK, 0, 1.5), seg(KEPT, 1.5, 3.0), seg('today', 3.0, 3.5)], 'en');

// Publishing again what was just confirmed, and publishing invented text.
const buffer = (mgr as unknown as { buffers: Map<string, unknown> }).buffers.get(SID);
const emit = (text: string) => (mgr as unknown as { emitSegment(b: unknown, text: string): void }).emitSegment(buffer, text);
emit(KEPT);
emit(JUNK);
mgr.removeAll();

const log = lines();
check('the added speaker is logged by the length of the name',
  log.some((l) => l.includes(`Added speaker (${NAME.length}-character name)`)), log);
check('a rename is logged as two lengths',
  log.some((l) => l.includes(`Updated speaker name: ${NAME.length} → ${RENAMED.length} characters`)), log);
check('an invented answer is logged by its length',
  log.some((l) => l.includes('Hallucination for') && l.includes(`: ${JUNK.length} characters`)), log);
check('an invented segment is logged by its length',
  log.some((l) => l.includes('Hallucination segment for') && l.includes(`: ${JUNK.length} characters`)), log);
check('an echo is logged by its length',
  log.some((l) => l.includes('Dedup skip for') && l.includes(`: ${KEPT.length} characters (same as last confirmed)`)), log);
check('invented text at publishing is logged by its length',
  log.some((l) => l.includes('Hallucination in emit for') && l.includes(`: ${JUNK.length} characters`)), log);
check('the kept segment is published once, with its words and the speaker\'s name',
  confirmed.filter((c) => c.text === KEPT && c.name === RENAMED).length === 1, confirmed);
check('no line of the log holds a name or a word', !log.some((l) => PRIVATE.test(l)), log);

console.log(`\n${checks} passed, ${failed} failed`);
if (failed) process.exit(1);
