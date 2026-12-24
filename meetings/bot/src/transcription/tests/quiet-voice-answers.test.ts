/**
 * Audio sent for transcription only because a voice was heard in it, under the level gates: it goes out
 * once, as a final, and whatever the STT answers, a text leaves the bot only when it came as a segment
 * that lies in the audio and carries a good score, final as it is. Checked on what the bot publishes,
 * through each way a window is finished, with the real STT client; the same answers over normal speech
 * are published as before.
 *   npx tsx src/transcription/tests/quiet-voice-answers.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { createBotPipeline } from '../bot-pipeline.js';
import type { Invocation } from '../../config/index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
console.log = ((log) => (...a: unknown[]) => { if (/✅|❌/.test(String(a[0]))) log(...a); })(console.log);

const SR = 16000, FRAME = 4096, WINDOW = 32768;
/** Voiced syllables, four a second, on a gliding pitch. */
function speech(rms: number, samples = WINDOW): Float32Array {
  let phase = 0;
  return new Float32Array(samples).map((_, n) => {
    const t = n / SR;
    phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * t))) / SR;
    return rms * 2 * Math.max(0, Math.sin(2 * Math.PI * 4 * t)) * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
  });
}
const QUIET = speech(0.006), NORMAL = speech(0.05);
const level = Math.sqrt(QUIET.reduce((s, v) => s + v * v, 0) / QUIET.length);
check('the quiet window is louder than the level at which text over it is taken for text over silence', level > 0.004 && level < 0.005, String(level));

const TEXT = 'jó napot kívánok mindenkinek';
const seg = (fields: string) => `{"text":"${TEXT}","language":"hu","language_probability":0.9,"duration":2,"segments":[{"text":"${TEXT}"${fields}}]}`;
const at = ',"start":0,"end":2';
/** Answers a quiet window must give no text for, as the STT sends them. */
const UNUSABLE: [string, string][] = [
  ['no score', seg(at)],
  ['a low score', seg(`${at},"avg_logprob":-1.1`)],
  ['an endless score', seg(`${at},"avg_logprob":1e999`)],
  ['a score that is not a number', seg(`${at},"avg_logprob":"-0.2"`)],
  ['no segments, text alone', `{"text":"${TEXT}","language":"hu"}`],
  ['an empty list of segments', `{"text":"${TEXT}","language":"hu","segments":[]}`],
  ['no end', seg(',"start":0,"avg_logprob":-0.2')],
  ['no start', seg(',"end":2,"avg_logprob":-0.2')],
  ['a segment of no length', seg(',"start":1,"end":1,"avg_logprob":-0.2')],
  ['an end before the start', seg(',"start":1.5,"end":1,"avg_logprob":-0.2')],
  ['a segment after the audio', seg(',"start":30,"end":31,"avg_logprob":-0.2')],
];
const GOOD = seg(`${at},"avg_logprob":-0.4`);

const WHOLE = { minAudioDuration: 60, submitInterval: 0.05, idleTimeoutSec: 0.15, maxBufferDuration: 90 };
type Way = { config: object; close?: boolean; feeds?: number; more?: (feed: (audio: Float32Array) => void) => Promise<void> };
/** Each way a text leaves the lane, by the settings that take it there. */
const WAYS: [string, Way][] = [
  ['the final request after a pause', { config: WHOLE }],
  ['the final request at the close', { config: { ...WHOLE, idleTimeoutSec: 60 }, close: true }],
  ['drafts on, none sent for a quiet voice', { config: { ...WHOLE, minAudioDuration: 0.5, idleTimeoutSec: 0.4 }, feeds: 2 }],
  ['a window cut at its longest', { config: { ...WHOLE, idleTimeoutSec: 60, maxBufferDuration: 1.9 }, close: true, feeds: 2 }],
];

/** One STT per case, told apart by its address, so the cases run side by side. */
const stts = new Map<string, () => string | Promise<string>>();
(globalThis as { fetch: unknown }).fetch = async (url: string) => new Response(await stts.get(new URL(url).host)!(), { status: 200 });

/** Feed `feeds` windows of one speaker, answer every request with `answer`, return all text published. */
async function published(audio: Float32Array, answer: (request: number) => string | Promise<string>, way: Way,
    over: Partial<Invocation> = {}, reconfirmSec = 0) {
  const texts: string[] = [];
  let requests = 0;
  const host = `stt-${stts.size}.test`;
  stts.set(host, () => answer(++requests));
  const rows = new Map<string, string>(), ends = new Map<string, number>();
  const pipe = createBotPipeline(
    { platform: 'google_meet', meetingUrl: 'https://meet.google.com/abc-defg-hij', botName: 'Vexa', redisUrl: 'redis://localhost:6379',
      transcribeEnabled: true, transcriptionServiceUrl: `http://${host}`, ...over } as Invocation,
    { async publish(s) { if (s.text.trim()) { texts.push(s.text); rows.set(s.segment_id, s.text); ends.set(s.text, s.end - s.start); } }, async retract(ids) { for (const id of ids) rows.delete(id); } },
    { config: way.config as never, reconfirmSec });
  await pipe.start();
  let ts = 1_800_000_000_000;
  const feed = (a: Float32Array) => { for (let i = 0; i < a.length; i += FRAME) { pipe.feedAudio(0, 'Anna', a.slice(i, i + FRAME), ts); ts += (FRAME / SR) * 1000; } };
  for (let w = 0; w < (way.feeds ?? 1); w++) { feed(audio); await sleep(150); }
  await way.more?.(feed);
  if (!way.close) await sleep(500);
  await pipe.stop();
  return { texts, rows: [...rows.values()], requests, ends };
}

for (const [way, how] of WAYS) {
  const good = await published(QUIET, () => GOOD, how);
  check(`${way}: a quiet window's text with times and a good score is published`, good.texts.includes(TEXT), JSON.stringify(good));
  if (how.config === WAYS[2][1].config) check(`${way}: the quiet window went out once, as its final`, good.requests === 1, JSON.stringify(good));
  const wrong: string[] = [];
  await Promise.all(UNUSABLE.map(async ([name, answer]) => {
    const r = await published(QUIET, () => answer, how);
    if (r.requests === 0 || r.texts.length) wrong.push(`${name}: ${JSON.stringify(r)}`);
  }));
  check(`${way}: ${UNUSABLE.length} answers without them publish nothing, final or draft`, wrong.length === 0, wrong.join('; '));
  const lost: string[] = [];
  await Promise.all(UNUSABLE.map(async ([name, answer]) => {
    const r = await published(NORMAL, () => answer, how);
    if (!r.texts.includes(TEXT)) lost.push(`${name}: ${JSON.stringify(r)}`);
  }));
  check(`${way}: over normal speech such answers are published as before`, lost.length === 0, lost.join('; '));
}

// With the second pass on, a quiet window is still sent once: its text is final as it is.
const drafts = { config: WHOLE, feeds: 1 };
const second = await published(QUIET, (n) => (n === 1 ? GOOD : GOOD.replaceAll(TEXT, 'invented')), drafts, {}, 10);
check('with the second pass on, a quiet window is transcribed once and its text is final', second.requests === 1 && second.rows.join() === TEXT, JSON.stringify(second));
const loud = await published(NORMAL, (n) => (n === 1 ? GOOD : seg(at).replaceAll(TEXT, 'jó napot kívánok')), drafts, {}, 10);
check('over normal speech the second pass needs no score, as before', loud.requests === 2 && loud.rows.join() === 'jó napot kívánok', JSON.stringify(loud));
// Each segment of a quiet answer stands on its own: the usable ones are published, the others are not.
const twoParts = (other: string) => () => `{"text":"x","language":"hu","segments":[{"text":"jó napot kívánok","start":0,"end":1,"avg_logprob":-0.3},{"text":"invented here",${other}}]}`;
for (const [name, other] of [
  ['no score', '"start":1,"end":2'],
  ['a low score', '"start":1,"end":2,"avg_logprob":-1.2'],
  ['a repeating segment (compression 2.5)', '"start":1,"end":2,"avg_logprob":-0.3,"compression_ratio":2.5'],
  ['blank text', '"text":"   ","start":1,"end":2,"avg_logprob":-0.3'],
  ['a segment over silence', '"start":2.1,"end":2.3,"avg_logprob":-0.3'],
] as const) {
  // The silence after the window arrives while its request is out: before it, a silent frame would show the
  // lane how quiet the room is, and the window would go out as normal speech.
  let sent = () => {}, fed = () => {};
  const out = new Promise<void>((r) => { sent = r; }), silence = new Promise<void>((r) => { fed = r; });
  const r = await published(QUIET, async () => { sent(); await silence; return twoParts(other)(); },
    { ...WAYS[0][1], more: async (feed) => { await out; feed(new Float32Array(FRAME)); fed(); } });
  check(`a quiet answer with one usable segment and one with ${name}: only the usable one is published`,
    r.requests === 1 && r.rows.join() === 'jó napot kívánok' && !r.texts.some((t) => t.includes('invented')), JSON.stringify(r));
}

// A window that is not quiet as a whole is not marked, and its answer is judged as before: text the
// STT places over a faint stretch at its end (a quiet voice, or another speaker bleeding through) is
// dropped as text over silence, final or draft, with the second pass on or off.
{
  const LOUD_SEC = NORMAL.length / SR, faint = speech(0.0045, Math.round(1.5 * SR));
  const tail = Math.sqrt(faint.reduce((sum, v) => sum + v * v, 0) / faint.length);
  check('the faint stretch is under the level at which text over it is taken for text over silence', tail < 0.004 && tail > 0.003, String(tail));
  const audio = new Float32Array(NORMAL.length + faint.length);
  audio.set(NORMAL); audio.set(faint, NORMAL.length);
  const end = audio.length / SR;
  const answer = () => `{"text":"x","language":"hu","segments":[{"text":"${TEXT}","start":0,"end":${LOUD_SEC.toFixed(3)},"avg_logprob":-0.3},`
    + `{"text":"invented here","start":${(LOUD_SEC + 0.02).toFixed(3)},"end":${(end - 0.02).toFixed(3)},"avg_logprob":-0.3}]}`;
  for (const reconfirmSec of [0, 10]) {
    const r = await published(audio, answer, { config: WHOLE }, {}, reconfirmSec);
    check(`over speech, a good-scored segment over a faint end is dropped as before (second pass ${reconfirmSec ? 'on' : 'off'})`,
      r.texts.includes(TEXT) && !r.texts.some((t) => t.includes('invented')), JSON.stringify(r));
  }
}

// A list of allowed languages sends an answer in another one again, pinned: that request is judged alike.
const repeat = (answer: string) => published(QUIET, (n) => (n === 1 ? GOOD : answer.replaceAll(TEXT, 'ezt senki sem mondta itt')), WAYS[0][1],
  { allowedLanguages: ['en', 'de'] } as Partial<Invocation>);
const usable = await repeat(GOOD), again = await repeat(seg(at));
check('a request repeated in an allowed language is held to the same',
  usable.texts.includes('ezt senki sem mondta itt') && again.requests === 2 && again.texts.length === 0, JSON.stringify([usable, again]));

// A quiet final's answer that claims more time than the window had: its text ends within the audio
// sent, and speech fed after the request went out is sent on its own and published.
{
  const NEWER = 'ezt később mondta valaki más';
  let fedNewer = false;
  const r = await published(QUIET, async (n) => {
    await sleep(400);
    return n === 1 ? seg(',"start":0,"end":30,"avg_logprob":-0.4')
      : `{"text":"${NEWER}","language":"hu","segments":[{"text":"${NEWER}","start":0,"end":2,"avg_logprob":-0.3}]}`;
  }, { config: { ...WHOLE, minAudioDuration: 0.5 }, close: true, feeds: 1, more: async (feed) => {
    await sleep(300);
    feed(NORMAL); fedNewer = true;
    await sleep(2500);
  } });
  const quietSec = QUIET.length / SR;
  check('a quiet final claiming 30 s ends within its own audio, and speech fed after it is still published',
    fedNewer && r.texts.includes(TEXT) && r.texts.includes(NEWER) && (r.ends.get(TEXT) ?? 99) <= quietSec + 0.01, JSON.stringify({ ...r, ends: [...r.ends], quietSec }));
}

if (failed) { console.error(`\n❌ quiet-voice-answers: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('✅ quiet-voice-answers: only text with times and a good score is taken from a quiet window');
process.exit(0);
