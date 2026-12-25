/**
 * A channel is handed from one person to the next: each person on it is heard in their own language. The
 * language pinned for the first speaker, and the text of theirs a reconfirmation is given as context, stay
 * theirs and are not carried to the next person on the channel. The STT here behaves like Whisper: asked in a
 * language it answers in it, asked freely it reports the language spoken. Whose audio a request holds is told
 * by its loudness; its text has a word for each quarter second, naming the speaker and their turn.
 */
import '../../../../../scripts/test-clock.mjs';
import { createGmeetPipeline } from '../../index.js';
import { setLogger } from '../../log.js';

setLogger(() => {});
const SR = 16000;
const FRAME = 4000;                                  // 250 ms
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let failed = 0;
const check = (name: string, ok: boolean, detail = '') => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok || !detail ? '' : ` — ${detail}`}`);
  if (!ok) failed++;
};

const SPEAKERS = { Anna: { level: 0.25, language: 'en' }, Ben: { level: 0.08, language: 'nl' } } as const;
type Who = keyof typeof SPEAKERS;
const speech = (who: Who) => Float32Array.from({ length: FRAME }, (_, i) => SPEAKERS[who].level * Math.sin(i / 7) * (1 + 0.5 * Math.sin(i / 900)));
const whose = (pcm: Float32Array): Who => {
  let sum = 0; for (const v of pcm) sum += v * v;
  return Math.sqrt(sum / pcm.length) > 0.1 ? 'Anna' : 'Ben';
};

type Call = { who: Who; turn: number; hint: string; prompt: string };
/** One turn: whose audio, on which channel, under which name (none: no single tile lit at its onset). */
type Turn = { who: Who; ch?: number; name?: string | null };
async function run(turns: Turn[], o: { reconfirmSec?: number; languageRecheckMs?: number; channelKey?: (ch: number) => string } = {}) {
  const calls: Call[] = [];
  let turn = 0;
  const reconfirmSec = o.reconfirmSec ?? 0;
  const pipe = createGmeetPipeline({
    transcribe: async (pcm, prompt, hint) => {
      const who = whose(pcm);
      const language = hint?.language ?? SPEAKERS[who].language;
      const text = Array.from({ length: Math.max(3, Math.round(pcm.length / FRAME)) }, () => `${who}${turn}${language}`).join(' ');
      calls.push({ who, turn, hint: hint?.language ?? 'free', prompt: prompt ?? '' });
      return { text, language, language_probability: hint ? 1 : 0.95, duration: pcm.length / SR, segments: [{ start: 0, end: pcm.length / SR, text }] };
    },
    sink: { segment: () => {}, draft: () => {}, finalize: () => {} },
    coverageLogIntervalMs: 0, onsetGapMs: 500, reconfirmSec, reconfirmIdleMs: 300,
    ...(o.languageRecheckMs ? { languageRecheckMs: o.languageRecheckMs } : {}),
    ...(o.channelKey ? { channelKey: o.channelKey, speakerSource: null } : {}),
    config: { submitInterval: 0.05, minAudioDuration: 0.5, confirmThreshold: 1 },
  });
  let ts = 1_800_000_000_000;
  for (const t of turns) {
    turn++;
    const name = t.name === null ? undefined : t.name ?? t.who;
    for (let i = 0; i < 8; i++) { pipe.feedAudio(t.ch ?? 0, name, speech(t.who), ts); ts += 250; await sleep(10); }
    await sleep(reconfirmSec > 0 ? 1500 : 120);
    ts += 2000;
  }
  await pipe.dispose();
  return calls;
}
const show = (c: Call[]) => JSON.stringify(c.map((x) => `${x.turn}:${x.who}<${x.hint}${x.prompt ? ` "${x.prompt}"` : ''}`));
const annaThenBen = (ben: Turn): Turn[] => [{ who: 'Anna' }, { who: 'Anna' }, { who: 'Anna' }, ben, ben, ben];

{
  const calls = await run(annaThenBen({ who: 'Ben' }));
  const anna = calls.filter((c) => c.who === 'Anna'), ben = calls.filter((c) => c.who === 'Ben');
  check('the first speaker\'s language is pinned for them', anna.some((c) => c.hint === 'en'), show(calls));
  check('the next person on the channel is not asked in the first speaker\'s language', ben.length > 0 && !ben.some((c) => c.hint === 'en'), show(calls));
  check('the next person gets a pin of their own', ben.some((c) => c.hint === 'nl'), show(calls));
}
{
  const calls = await run(annaThenBen({ who: 'Ben' }), { reconfirmSec: 10 });
  const ben = calls.filter((c) => c.who === 'Ben');
  check('a speaker\'s reconfirmation is given their own earlier turn as context',
    ben.some((c) => c.prompt.includes(`Ben${c.turn - 1}`)), show(calls));
  check('the next person\'s requests carry none of the first speaker\'s text',
    ben.length > 0 && !ben.some((c) => c.prompt.includes('Anna')), show(calls));
}
{
  // The next person's turns open with no single tile lit: they carry no name.
  const calls = await run(annaThenBen({ who: 'Ben', name: null }), { reconfirmSec: 10 });
  const ben = calls.filter((c) => c.who === 'Ben');
  check('an unnamed next turn is not asked in the first speaker\'s language', ben.length > 0 && !ben.some((c) => c.hint === 'en'), show(calls));
  check('an unnamed next turn carries none of the first speaker\'s text', !ben.some((c) => c.prompt.includes('Anna')), show(calls));
}
{
  // A host whose channels are people (its own channel identity), two of them showing the same name.
  const sam = (who: Who): Turn => ({ who, ch: who === 'Anna' ? 0 : 1, name: 'Sam' });
  const calls = await run([sam('Anna'), sam('Anna'), sam('Anna'), sam('Ben'), sam('Ben'), sam('Ben'), sam('Anna')],
    { channelKey: (ch) => `person-${ch}` });
  const ben = calls.filter((c) => c.who === 'Ben'), anna = calls.filter((c) => c.who === 'Anna');
  check('a host\'s own identities: two people of one name keep their own languages',
    ben.length > 0 && !ben.some((c) => c.hint === 'en') && ben.some((c) => c.hint === 'nl') && !anna.some((c) => c.hint === 'nl'), show(calls));
}
{
  // Ben's turns on channel 1 open while Anna's tile is lit, so they are bound to her name. Neither
  // channel's language or context reaches the other.
  const misbound: Turn = { who: 'Ben', ch: 1, name: 'Anna' };
  const calls = await run([{ who: 'Anna' }, { who: 'Anna' }, { who: 'Anna' }, misbound, misbound, misbound, misbound, { who: 'Anna' }, { who: 'Anna' }],
    { reconfirmSec: 10, languageRecheckMs: 2500 });
  const after = calls.filter((c) => c.who === 'Anna' && c.turn >= 8), ben = calls.filter((c) => c.who === 'Ben');
  check('a name pinned on one channel is not carried to another', ben.length > 0 && !ben.some((c) => c.hint === 'en'), show(calls));
  check('a name misbound on one channel does not move the pin on another',
    after.length > 0 && !after.some((c) => c.hint === 'nl'), show(calls));
  check('a name misbound on one channel gives no context to another', !after.some((c) => c.prompt.includes('Ben')), show(calls));
}

console.log(failed === 0 ? '\n✅ speaker-language: all checks passed' : `\n❌ speaker-language: ${failed} check(s) failed`);
process.exit(failed === 0 ? 0 : 1);
