/**
 * A segment the STT places over silence is dropped at the source ("Thank you." / "Продолжение
 * следует…" at the end of a voice note): its audio is checked, not just its confidence.
 *   npx tsx src/silent-segment.test.ts
 */
import { createServer } from 'node:http';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { TranscriptionClient } from '../index.js';
import { setLogger } from '../log.js';

setLogger(() => {});
if (process.env.SILENT_SEGMENT_FLOOR) {
  // Child run: which scores a quiet-voice request keeps under this process's strict threshold.
  const { isSureOfQuietVoice } = await import('../confidence.js');
  const kept = [-1, -0.5].find((x) => isSureOfQuietVoice(x));          // the lowest score kept
  const dropped = [-0.55, -1.05].find((x) => !isSureOfQuietVoice(x));   // the highest dropped
  console.log(`kept ${kept}, dropped ${dropped}`);
  process.exit(0);
}
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };

let logprob: number | string | undefined = -0.2;
/** When set, the next answers are this body, as the STT would send it. */
let raw: string | undefined;
const server = createServer((req, res) => {
  req.resume();
  req.on('end', () => {
    res.writeHead(200, { 'content-type': 'application/json' });
    if (raw !== undefined) { res.end(raw); return; }
    res.end(JSON.stringify({ text: 'семнадцать Thank you.', language: 'ru', duration: 4, segments: [
      { start: 0, end: 1.5, text: 'семнадцать', avg_logprob: logprob, no_speech_prob: 0.01 },
      { start: 2, end: 4, text: 'Thank you.', avg_logprob: -0.3, no_speech_prob: 0.2 },
    ] }).replace('"endless"', '1e999'));
  });
});
await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
const url = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
const pcm = new Float32Array(4 * 16000);
pcm.fill(0.05, 0, 1.5 * 16000);                     // speech for 1.5 s, then silence
const r = await new TranscriptionClient({ serviceUrl: url, maxRetries: 0 }).transcribe(pcm, 'ru');
check('the spoken segment is kept', r.segments.some((s) => s.text === 'семнадцать'), JSON.stringify(r.segments));
check('the segment over silence is dropped, and so is its text', !r.segments.some((s) => s.text.includes('Thank')) && !r.text.includes('Thank'), JSON.stringify(r));
check('the answer says where it dropped one, by its times, and holds none of its words',
  JSON.stringify(r.overSilence) === JSON.stringify([{ start: 2, end: 4 }]), JSON.stringify(r.overSilence));
const spoken = new Float32Array(4 * 16000).fill(0.05);
const whole = await new TranscriptionClient({ serviceUrl: url, maxRetries: 0 }).transcribe(spoken, 'ru');
check('an answer that dropped nothing says nothing of it', whole.overSilence === undefined && whole.segments.length === 2, JSON.stringify(whole));

// A quiet microphone: the first segment averages under the threshold over its own pauses.
let phase = 0;
const quiet = new Float32Array(4 * 16000), pulses = new Float32Array(4 * 16000), glide = new Float32Array(4 * 16000);
for (let i = 0; i < 1.5 * 16000; i++) {
  phase += (2 * Math.PI * 140 * (1 + 0.2 * Math.sin(i / 2500))) / 16000;
  const tones = Math.sin(phase) + 0.8 * Math.sin(2 * phase) + 0.6 * Math.sin(3 * phase);
  quiet[i] = 0.006 * Math.max(0, Math.sin((2 * Math.PI * 4 * i) / 16000)) * tones;
}
// Noise that comes and goes at the same level, in both segments.
for (let i = 0; i < pulses.length; i++) pulses[i] = (((i * 7919) % 1009) / 504.5 - 1) * (i % 4096 < 1536 ? 0.0085 : 0);
// One tone gliding up from 100 Hz, as loud as the quiet voice.
for (let i = 0; i < glide.length; i++) glide[i] = 0.0052 * Math.sin((2 * Math.PI * (100 + (15 * i) / 16000) * i) / 16000);
const lane = (keepQuietVoice: boolean) => new TranscriptionClient({ serviceUrl: url, maxRetries: 0, keepQuietVoice });
/** A request sent only for a quiet voice (the lane marks it). */
const heard = (audio: Float32Array, keepQuietVoice = true) => lane(keepQuietVoice).transcribe(audio, 'ru', undefined, { quietVoiceOnly: true });
const off = await heard(quiet, false);
check('by default text over quiet speech is dropped, also for a quiet-voice request', off.segments.length === 0, JSON.stringify(off));
const plain = await lane(true).transcribe(quiet, 'ru');
check('with keepQuietVoice on, a request not marked as a quiet voice drops it as before', plain.segments.length === 0 && plain.text === '', JSON.stringify(plain));
const on = await heard(quiet);
check('keepQuietVoice keeps it for a quiet-voice request, and not the text over the silence after it', on.text === 'семнадцать', JSON.stringify(on));
const noisy = await heard(pulses);
check('keepQuietVoice keeps nothing over noise with pauses', noisy.segments.length === 0, JSON.stringify(noisy));
const tone = await heard(glide);
check('nor over a gliding tone', tone.segments.length === 0, JSON.stringify(tone));
logprob = -1.1;
const unsure = await heard(quiet);
check('nor text over quiet speech that the STT was unsure of', unsure.segments.length === 0, JSON.stringify(unsure));
for (const [name, value] of [['no score', undefined], ['an endless score', 'endless'], ['a score that is not a number', '-0.2']] as const) {
  logprob = value;
  const r = await heard(quiet);
  check(`nor text the STT gave ${name}`, r.segments.length === 0, JSON.stringify(r));
}

// A request sent only because a voice was heard in it: its answer counts only as segments with times
// and a good score, whatever the audio's level.
const loud = new Float32Array(2 * 16000).fill(0.05);
const marked = (body: string, audio = loud, client = lane(false)) => { raw = body; return client.transcribe(audio, 'hu', undefined, { quietVoiceOnly: true }); };
const one = (fields: string) => `{"text":"jó napot","language":"hu","segments":[{"text":"jó napot"${fields}}]}`;
const at = ',"start":0,"end":1.5';
for (const [name, body] of [
  ['text alone', '{"text":"jó napot","language":"hu"}'], ['no segments', '{"text":"jó napot","language":"hu","segments":[]}'],
  ['no score', one(at)], ['a score under -1', one(`${at},"avg_logprob":-1.05`)], ['an endless score', one(`${at},"avg_logprob":1e999`)],
  ['no end', one(',"start":0,"avg_logprob":-0.2')], ['no start', one(',"end":1.5,"avg_logprob":-0.2')],
  ['an end at the start', one(',"start":1,"end":1,"avg_logprob":-0.2')], ['a start past the audio', one(',"start":2.5,"end":3,"avg_logprob":-0.2')],
] as const) {
  const r = await marked(body);
  check(`a quiet-voice request keeps nothing of an answer with ${name}`, r.text === '' && r.segments.length === 0, JSON.stringify(r));
  const plain = await (raw = body, lane(false).transcribe(loud, 'hu'));
  check(`  …while over the same normal speech an unmarked request keeps it as before`, plain.text === 'jó napot', JSON.stringify(plain));
}
const sure = await marked(one(`${at},"avg_logprob":-1`));
check('a quiet-voice request keeps a segment with times and a score of -1', sure.text === 'jó napot' && sure.segments.length === 1, JSON.stringify(sure));
const half = await marked(`{"text":"x","language":"hu","segments":[{"text":"jó napot"${at},"avg_logprob":-0.3},{"text":"invented","start":1.5,"end":2}]}`);
check('of two segments it keeps the one with a score and leaves the other out', half.text === 'jó napot' && half.segments.length === 1, JSON.stringify(half));
const repeating = await marked(`{"text":"x","language":"hu","segments":[{"text":"jó napot"${at},"avg_logprob":-0.3},{"text":"invented","start":1.5,"end":2,"avg_logprob":-0.3,"compression_ratio":2.5}]}`);
check('a segment the always-on rule drops (compression 2.5) is left out too', repeating.text === 'jó napot' && repeating.segments.length === 1, JSON.stringify(repeating));
const speechThenSilence = new Float32Array(2 * 16000).fill(0.05, 0, 16000);
const overSilence = await marked(`{"text":"x","language":"hu","segments":[{"text":"jó napot","start":0,"end":1,"avg_logprob":-0.3},{"text":"invented","start":1.2,"end":2,"avg_logprob":-0.3}]}`, speechThenSilence);
check('and so is a segment over silence', overSilence.text === 'jó napot' && overSilence.segments.length === 1, JSON.stringify(overSilence));
const blank = await marked(`{"text":"x","language":"hu","segments":[{"text":"jó napot"${at},"avg_logprob":-0.3},{"text":"   ","start":1.5,"end":2,"avg_logprob":-0.3}]}`);
check('a segment with blank text is left out', blank.text === 'jó napot' && blank.segments.length === 1, JSON.stringify(blank));
const past = await marked(one(',"start":0,"end":30,"avg_logprob":-0.4'));
check('a segment claiming to end past the audio sent ends where the audio ends', past.text === 'jó napot' && past.segments[0]?.end === 2, JSON.stringify(past));
const plainPast = await (raw = one(',"start":0,"end":30,"avg_logprob":-0.4'), lane(false).transcribe(loud, 'hu'));
check('  …an unmarked request keeps its end as before', plainPast.segments[0]?.end === 30, JSON.stringify(plainPast));
raw = undefined;

// The floor of -1 holds whatever the strict threshold is set to; it only ever raises it.
const floor = (env: string) => spawnSync(process.execPath, [...process.execArgv, fileURLToPath(import.meta.url)],
  { env: { ...process.env, VEXA_STRICT_MIN_AVG_LOGPROB: env, SILENT_SEGMENT_FLOOR: '1' }, encoding: 'utf8' }).stdout.trim();
check('a strict threshold set to -5 does not lower it', floor('-5') === 'kept -1, dropped -1.05', floor('-5'));
check('nor one that is not a number', floor('lots') === 'kept -1, dropped -1.05', floor('lots'));
check('a strict threshold of -0.5 raises it', floor('-0.5') === 'kept -0.5, dropped -0.55', floor('-0.5'));
server.close();
if (failed) process.exit(1);
console.log('✅ silent-segment: text the STT places over silence never reaches the transcript');
