/**
 * A stretch in which a voice was heard, that was sent and answered, and that got no text is reported as a missing
 * range with a reason of its own, apart from audio that was never sent; noise and a normal call report none. The
 * coverage says how loud the voiced frames were and how much text was cut as over silence. Published text is the
 * same as without the report: the last line prints a digest of everything published, to compare across versions.
 * One case goes through the real speech client, against a local service, so its own cut over silence is used.
 *   npx tsx src/pipeline/tests/voice-without-text.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { createHash } from 'node:crypto';
import { createServer } from 'node:http';
import { TranscriptionClient } from '@vexa/transcribe-whisper';
import { createGmeetPipeline, formatCoverage } from '../../index.js';
import { setLogger } from '../../log.js';

setLogger(() => {});
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const SR = 16000, FRAME = 4096;
const NO_TEXT = 'voice heard, no text kept', CUT = 'voice heard, its text cut as over silence';
let seed = 7;
const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
/** Voiced syllables, four a second, on a gliding pitch with overtones. */
const speech = (rms: number) => {
  let phase = 0;
  return (n: number): number => {
    const t = n / SR, syllable = Math.max(0, Math.sin(2 * Math.PI * 4 * t));
    phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * t))) / SR;
    return rms * 2 * syllable * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
  };
};
const noise = (rms: number) => (): number => (rnd() * 2 - 1) * Math.sqrt(3) * rms;
/** A square wave whose every frame has exactly this RMS. */
const level = (rms: number) => (n: number): number => (n % 2 ? rms : -rms);

type Answer = (sec: number) => Record<string, unknown>;
const published: unknown[] = [];

/** One turn per signal, each on its own channel, every request answered by `answer`. */
async function call(turns: [(n: number) => number, number][], answer: Answer | ((pcm: Float32Array, hint?: { quietVoiceOnly?: boolean }) => Promise<unknown>), quietVoice = false, settleMs = 0) {
  const texts: string[] = [];
  const pipe = createGmeetPipeline({
    transcribe: async (pcm, _prompt, hint) => (answer.length === 2 ? await (answer as (p: Float32Array, h?: { quietVoiceOnly?: boolean }) => Promise<unknown>)(pcm, hint) : (answer as Answer)(pcm.length / SR)) as never,
    sink: {
      segment(s) { if (s.text.trim()) texts.push(s.text); published.push([s.speaker_key, s.text, s.start, s.end, s.completed]); },
      draft(s) { published.push(['draft', s.speaker_key, s.text, s.start]); },
      finalize() {},
    },
    coverageLogIntervalMs: 0, config: { submitInterval: 0.05, quietVoice },
  });
  let ts = 1_800_000_000_000;
  for (const [channel, [signal, sec]] of turns.entries()) {
    for (let n = 0; n < Math.round((sec * SR) / FRAME); n++) {
      const f = new Float32Array(FRAME);
      for (let k = 0; k < FRAME; k++) f[k] = signal(n * FRAME + k);
      pipe.feedAudio(channel, `Speaker ${channel}`, f, ts += (FRAME / SR) * 1000);
      if (n % 4 === 0) await new Promise((r) => setTimeout(r, 5));
    }
  }
  if (settleMs) await new Promise((r) => setTimeout(r, settleMs));
  await pipe.dispose();
  const c = pipe.coverage();
  const lanes = (pipe as { laneLevels?: () => { lane: string; activeSec: number; activeRmsP50: number; activeRmsP10: number; overSilenceSec: number }[] }).laneLevels?.() ?? [];
  return { texts, missing: pipe.missingRanges(), c, line: formatCoverage(c), lanes };
}

const TEXT = 'good morning everyone';
const spoken: Answer = (sec) => ({ text: TEXT, language: 'en', duration: sec, segments: [{ text: TEXT, start: 0, end: sec, avg_logprob: -0.2 }] });
const empty: Answer = (sec) => ({ text: '', language: 'en', duration: sec, segments: [] });
/** What the speech client gives back when it cut every segment as placed over silence. */
const cutOverSilence: Answer = (sec) => ({ text: '', language: 'en', duration: sec, segments: [], overSilence: [{ start: 0, end: sec }] });
const sec = (r: { startMs: number; endMs: number }[]) => r.reduce((n, x) => n + (x.endMs - x.startMs) / 1000, 0);

{
  const r = await call([[speech(0.05), 4]], spoken);
  check('a normal call: its text is published and no stretch is reported', r.texts.length > 0 && r.missing.length === 0, JSON.stringify(r.missing));
}
{
  const r = await call([[speech(0.05), 4]], empty);
  check('a voice answered with no text: the stretch is reported', r.missing.length === 1 && r.missing[0].reason === NO_TEXT && sec(r.missing) >= 1, JSON.stringify(r.missing));
  check('  …under the speaker it was heard from, and nothing is published for it', r.missing[0]?.speakerName === 'Speaker 0' && r.texts.length === 0, JSON.stringify(r));
  check('  …and it is still counted as no speech, not as dropped', r.c.droppedSec === 0 && r.c.noSpeechSec > 0, r.line);
}
{
  const r = await call([[speech(0.006), 4]], cutOverSilence, true);
  check('a quiet voice whose text was cut as over silence: the stretch is reported with that reason',
    r.missing.length === 1 && r.missing[0].reason === CUT && sec(r.missing) >= 1, JSON.stringify(r.missing));
  check('  …and the seconds cut are counted', r.c.overSilenceSec >= 1 && r.line.includes(` over_silence=${r.c.overSilenceSec}s `), r.line);
}
for (const [name, answer] of [['no text', empty], ['text cut as over silence', cutOverSilence]] as const) {
  const r = await call([[noise(0.05), 4]], answer);
  check(`noise answered with ${name}: nothing is reported`, r.missing.length === 0, JSON.stringify(r.missing));
}
{
  const r = await call([[speech(0.05), 0.5]], empty);
  check('a voice of under a second answered with no text: nothing is reported', r.missing.length === 0, JSON.stringify(r.missing));
}
{
  // One lane at 0.01 for a second, another at 0.04 for three: a quarter of the voiced audio is the quiet one.
  const r = await call([[level(0.01), 1], [level(0.04), 3]], spoken);
  const near = (a: number, b: number) => Math.abs(a - b) <= b * 0.03;
  check('the middle loudness of the frames heard is the louder lane\'s', near(r.c.activeRmsP50, 0.04), r.line);
  check('the 10th percentile is the quieter lane\'s', near(r.c.activeRmsP10, 0.01), r.line);
  check('the coverage line carries both', r.line.includes(` active_rms_p50=${r.c.activeRmsP50} active_rms_p10=${r.c.activeRmsP10} `), r.line);
  const [quiet, loud] = r.lanes;
  check('each speaker lane has its own numbers, named by its channel', r.lanes.length === 2 && quiet.lane === 'ch-0' && loud.lane === 'ch-1'
    && near(quiet.activeRmsP50, 0.01) && near(loud.activeRmsP50, 0.04) && quiet.activeSec > 0.8 && loud.activeSec > 2.8 && quiet.overSilenceSec === 0, JSON.stringify(r.lanes));
}
{
  const r = await call([[level(0.001), 3]], empty);
  check('a frame under the silence threshold is not counted', r.c.activeRmsP50 === 0 && r.c.activeRmsP10 === 0, r.line);
}
{
  // A final whose one kept segment is a known invented phrase and whose rest was cut over silence: the cut
  // span and the whole window are one range, not two that overlap.
  const r = await call([[speech(0.05), 4]], (s) => ({
    text: 'Bye.', language: 'en', duration: s, segments: [{ text: 'Bye.', start: 0, end: 0.5, avg_logprob: -0.2 }],
    overSilence: [{ start: 0.5, end: s }],
  }));
  check('a cut span inside a window reported whole is one range', r.missing.length === 1 && r.missing[0].reason === CUT, JSON.stringify(r.missing));
  check('  …and a draft\'s cut tail is not counted as cut: only the final\'s', r.c.overSilenceSec > 0 && r.c.overSilenceSec <= 4.2, r.line);
}
{
  // A melody with vibrato and overtones passes the pitch check; an answer that only marks music claims no voice.
  let phase = 0;
  const notes = [262, 294, 330, 392];
  const melody = (n: number) => {
    const t = n / SR, f = notes[Math.floor(t / 0.4) % 4] * (1 + 0.02 * Math.sin(2 * Math.PI * 5 * t));
    phase += (2 * Math.PI * f) / SR;
    return 0.006 * (Math.sin(phase) + 0.6 * Math.sin(2 * phase) + 0.4 * Math.sin(3 * phase));
  };
  for (const marker of ['[Music]', '♪ ♪', '(музыка)']) {
    const r = await call([[melody, 4]], (s) => ({ text: marker, language: 'en', duration: s, segments: [{ text: marker, start: 0, end: s, avg_logprob: -0.2 }] }), true);
    check(`music answered with "${marker}" is not reported as a voice`, r.missing.length === 0, JSON.stringify(r.missing));
  }
}
{
  // Through the real speech client: a quiet voice whose one segment the client cuts as placed over silence.
  const server = createServer((req, res) => {
    req.resume();
    req.on('end', () => {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ text: TEXT, language: 'en', duration: 4, segments: [{ text: TEXT, start: 0, end: 4, avg_logprob: -0.2, no_speech_prob: 0.1 }] }));
    });
  });
  await new Promise<void>((done) => server.listen(0, '127.0.0.1', done));
  const client = new TranscriptionClient({ serviceUrl: `http://127.0.0.1:${(server.address() as { port: number }).port}`, maxRetries: 0 });
  // At 0.005 the window lies under the client's silence level (RMS 0.004); at 0.006 it lies above it and its text is kept.
  const r = await call([[speech(0.005), 4]], (pcm, hint) => client.transcribe(pcm, 'en', undefined, { quietVoiceOnly: hint?.quietVoiceOnly }), true);
  server.close();
  check('through the real client, a quiet voice whose text it cut is reported with that reason',
    r.missing.length === 1 && r.missing[0].reason === CUT && sec(r.missing) >= 1 && r.texts.length === 0, JSON.stringify(r));
  check('  …and the seconds it cut are counted', r.c.overSilenceSec >= 1, r.line);
}

{
  // The drafts were heard as text; the last answer, the final, came back with every segment cut as over silence.
  // The draft is published for that audio, so none of it counts as cut and nothing is reported.
  let calls = 0;
  const r = await call([[speech(0.05), 4]], async (pcm: Float32Array, _hint?: unknown) =>
    (++calls === 1 ? spoken(pcm.length / SR) : cutOverSilence(pcm.length / SR)), false, 20_000);
  check('an empty final over a standing draft: the draft is published', r.texts.length > 0, JSON.stringify(r.texts));
  check('  …and no second of it is counted as cut, nor reported', r.c.overSilenceSec === 0 && r.missing.length === 0, `${r.line} ${JSON.stringify(r.missing)}`);
}

console.log(`published ${createHash('sha256').update(JSON.stringify(published)).digest('hex')}`);
console.log(failed === 0 ? '\n✅ voice-without-text: all checks passed' : `\n❌ voice-without-text: ${failed} check(s) failed`);
process.exit(failed === 0 ? 0 : 1);
