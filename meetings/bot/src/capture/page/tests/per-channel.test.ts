/**
 * Google Meet: a frame carries the one lit name, unless that person is speaking on another channel. A tile's light
 * comes on after the voice and goes out after it, so a short reply begins under the light of whoever spoke before.
 *
 * Runs without a browser: the page's modules are stand-ins and the page function under test is the real one; what it
 * hands over is then put through the real transcription lane.
 * Run: npx tsx src/capture/page/tests/per-channel.test.ts
 */
import '../../../../scripts/test-clock.mjs';
import { createGmeetPipeline, type TranscriptSegment } from '@vexa/gmeet-pipeline';
import { startPerChannelCapture } from '../per-channel.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

const SR = 16000, FRAME_MS = 250;
const START = 1_800_000_000_000;
const VOICE = 0.2, LOW = 0.01;            // peaks: speech, and a breath or a room that the capture still hands on
const sound = (peak: number): Float32Array => Float32Array.from({ length: (SR * FRAME_MS) / 1000 }, (_, i) => peak * Math.sin(i / 7) * (1 + 0.5 * Math.sin(i / 900)));
const page = globalThis as unknown as Record<string, any>;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

type Frame = { channel: number; name?: string; peak: number; ts: number };
/** `ms` of time: which channels sound, in the order their frames come (none: nobody), which of them are too low for
 *  speech, and who is lit. */
type Stretch = { channels: number[]; low?: number[]; lit: string[]; ms: number };

/** What the page hands to the bot for these stretches. */
async function capture(stretches: Stretch[]): Promise<Frame[]> {
  const frames: Frame[] = [];
  let lit: string[] = [], now = START, onAudio: (index: number, pcm: Float32Array) => void = () => {};
  page.__vexaGmeetSpeakers = page.__vexaGmeetCapture = undefined;
  page.VexaBrowserUtils = {
    createGmeetSpeakers: () => ({ litNames: () => lit, reportTrackAudio: () => {} }),
    createGmeetCapture: (opts: any) => { onAudio = opts.onAudio; return { start: async () => {} }; },
  };
  page.__vexaNamedAudioData = (channel: number, name: string, pcm: number[], ts: number) => { frames.push({ channel, name, peak: pcm[0], ts }); };
  page.__vexaPerSpeakerAudioData = (channel: number, pcm: number[], ts: number) => { frames.push({ channel, peak: pcm[0], ts }); };
  await startPerChannelCapture({});
  const clock = Date.now;
  try {
    Date.now = () => now;
    for (const s of stretches) {
      lit = s.lit;
      for (let t = 0; t < s.ms; t += FRAME_MS) {
        for (const channel of s.channels) onAudio(channel, Float32Array.of(s.low?.includes(channel) ? LOW : VOICE));
        now += FRAME_MS;
      }
    }
  } finally { Date.now = clock; }
  return frames;
}
const names = (frames: Frame[], channel: number): string => frames.filter((f) => f.channel === channel).map((f) => f.name ?? '-').join(' ');

/** Who the transcript names on each channel. */
async function speakers(frames: Frame[], channel: number): Promise<string[]> {
  const out: TranscriptSegment[] = [];
  let n = 0;
  const lane = createGmeetPipeline({
    transcribe: async (pcm) => {
      const text = `words of number ${++n}`, end = pcm.length / SR;
      return { text, language: 'en', language_probability: 0.95, duration: end, segments: [{ start: 0, end, text }] };
    },
    sink: { segment: (s) => { out.push(s); }, draft: () => {}, finalize: () => {} },
    coverageLogIntervalMs: 0,
    config: { submitInterval: 0.05, minAudioDuration: 0.5, confirmThreshold: 1 },
  });
  for (const f of frames) { lane.feedAudio(f.channel, f.name, sound(f.peak), f.ts); await sleep(10); }
  await sleep(120);
  await lane.dispose();
  return [...new Set(out.filter((s) => s.speaker_key?.startsWith(`ch-${channel}:`)).map((s) => s.speaker))];
}

const anna: Stretch = { channels: [0], lit: ['Anna'], ms: 3000 };

{
  const frames = await capture([anna, { channels: [1], lit: ['Anna'], ms: 750 }, { channels: [1], lit: ['Ben'], ms: 250 }]);
  check('a reply that begins under the light of the speaker before is not named after them', names(frames, 1) === '- - - Ben', names(frames, 1));
  check('the speaker before keeps their name', !names(frames, 0).includes('-'), names(frames, 0));
  const who = await speakers(frames, 1);
  check('the transcript gives the whole reply to the one who said it', who.join() === 'Ben', JSON.stringify(who));
}
{
  const frames = await capture([anna, { channels: [1], lit: ['Anna'], ms: 750 }, { channels: [0], lit: ['Anna'], ms: 1000 }]);
  const who = await speakers(frames, 1);
  check('a reply whose speaker is never lit alone has no name, not another\'s', names(frames, 1) === '- - -' && who.join() === 'Speaker', `${names(frames, 1)} ${JSON.stringify(who)}`);
}
{
  const frames = await capture([anna, { channels: [0, 1], lit: ['Anna'], ms: 500 }, { channels: [1], lit: ['Ben'], ms: 1000 }, { channels: [0, 1], lit: ['Anna'], ms: 500 }]);
  check('someone who goes on speaking keeps their own name while only the other is lit',
    !names(frames, 1).includes('Anna') && (await speakers(frames, 1)).join() === 'Ben', names(frames, 1));
}
// The channels' frames come in no fixed order: whoever is lit is named, whichever channel's frame is first under the light.
for (const both of [[0, 1], [1, 0]]) {
  const order = `channel ${both[0]} first`;
  const ben: Stretch = { channels: [1], lit: ['Ben'], ms: 3000 };
  {
    const frames = await capture([ben, { channels: both, low: [1], lit: ['Ben'], ms: 500 }, { channels: both, low: [1], lit: ['Anna'], ms: 2000 }]);
    const who = [await speakers(frames, 0), await speakers(frames, 1)];
    check(`a speaker is named although low sound goes on where the last one spoke, ${order}`,
      names(frames, 0) === `- -${' Anna'.repeat(8)}` && who[0].join() === 'Anna' && who[1].join() === 'Ben', `${names(frames, 0)} | ${names(frames, 1)} ${JSON.stringify(who)}`);
  }
  {
    const frames = await capture([ben, { channels: both, lit: ['Ben'], ms: 500 }, { channels: both, lit: ['Anna'], ms: 1500 }]);
    check(`and although the last one is still speaking, ${order}`,
      names(frames, 0) === `- -${' Anna'.repeat(6)}` && (await speakers(frames, 0)).join() === 'Anna', `${names(frames, 0)} | ${names(frames, 1)}`);
  }
  {
    const frames = await capture([anna, { channels: both, lit: ['Anna'], ms: 500 }, { channels: [1], lit: ['Ben'], ms: 1000 }, { channels: both, lit: ['Anna'], ms: 1000 }]);
    check(`someone who speaks again after another is named, ${order}`, names(frames, 0) === `Anna${' Anna'.repeat(17)}`, `${names(frames, 0)} | ${names(frames, 1)}`);
  }
  {
    const frames = await capture([{ channels: [2], lit: ['Cleo'], ms: 3000 }, { channels: both, lit: ['Cleo'], ms: 500 }, { channels: both, lit: ['Anna'], ms: 1000 }]);
    check(`of two who begin at once the lit one is named, ${order}`, (await speakers(frames, 0)).join() === 'Anna', `${names(frames, 0)} | ${names(frames, 1)}`);
  }
}
for (const both of [[0, 2], [2, 0]]) {
  const frames = await capture([anna, { channels: [0], low: [0], lit: [], ms: 1500 }, { channels: both, low: [0], lit: ['Anna'], ms: 1000 }]);
  check(`a speaker is named on a new channel although low sound goes on in the old one, channel ${both[0]} first`,
    names(frames, 2) === 'Anna Anna Anna Anna', names(frames, 2));
}
{
  // Anna and Ben share channel 0 without a pause between them; then Cleo replies under Ben's light.
  const frames = await capture([anna, { channels: [0], lit: ['Ben'], ms: 2000 }, { channels: [1], lit: ['Ben'], ms: 500 }]);
  check('a channel handed on without a pause has its new name for its own', names(frames, 0).endsWith('Ben Ben') && names(frames, 1) === '- -', `${names(frames, 0)} | ${names(frames, 1)}`);
}
{
  const frames = await capture([anna, { channels: [2], lit: ['Anna'], ms: 2000 }]);
  check('a speaker whose sound moves to another channel is named there once the first has been silent for a second',
    names(frames, 2) === '- - - - Anna Anna Anna Anna' && (await speakers(frames, 2)).join() === 'Anna', names(frames, 2));
}
{
  const frames = await capture([anna, { channels: [1], lit: ['Ben'], ms: 1000 }, { channels: [], lit: [], ms: 1500 }, { channels: [1], lit: ['Anna'], ms: 500 }, { channels: [0], lit: ['Cleo'], ms: 500 }]);
  check('a light that fits its voice names every frame, whoever had the channel before',
    names(frames, 1) === 'Ben Ben Ben Ben Anna Anna' && names(frames, 0).endsWith('Anna Cleo Cleo'), `${names(frames, 0)} | ${names(frames, 1)}`);
}

console.log(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ the names on Google Meet\'s frames: all checks passed');
process.exit(failed ? 1 : 0);
