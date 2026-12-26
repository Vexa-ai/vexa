/**
 * Forgetting a channel, as its speaker asked: nothing held of it is sent or published any more, the drafts already
 * shown are withdrawn, and the other channels do not notice.
 *   npx tsx src/pipeline/tests/forget.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { createGmeetPipeline } from '../gmeet-pipeline.js';
import { setLogger } from '../../log.js';
import type { TranscriptSegment } from '../../contracts/transcript-v1.js';

setLogger(() => {});
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const SR = 16000, FRAME = 1024, FRAME_MS = FRAME / SR * 1000;
const LOW = { pauseFinalMs: 500, idleTimeoutSec: 1, submitInterval: 1, maxBufferDuration: 10, confirmThreshold: 1, pipelineDrafts: true, minAudioDuration: 0.75 };
const LOUD = { 0: 0.3, 1: 0.1 } as Record<number, number>;
const speech = (ch: number) => Float32Array.from({ length: FRAME }, (_, i) => LOUD[ch] * Math.sin(i * 0.07) * (1 + 0.3 * Math.sin(i * 0.003)));

const state = new Map<string, { who: string; text: string; completed: boolean }>();
const confirmed: string[] = [];
const set = (s: TranscriptSegment, completed: boolean) => {
  if (!s.text.trim()) { state.delete(s.segment_id); return; }
  if (completed) confirmed.push(s.speaker);
  state.set(s.segment_id, { who: s.speaker, text: s.text, completed });
};
const asked: string[] = [];
let delay = 40;
let onWay: (() => boolean)[] = [];
const lane = createGmeetPipeline({
  transcribe: async (pcm, _prompt, hint) => {
    const who = pcm.some((v) => Math.abs(v) > 0.2) ? 'Ada' : 'Lin';
    asked.push(who);
    if (who === 'Ada') onWay.push(() => hint?.wanted?.() !== false);
    await sleep(delay);
    const sec = pcm.length / SR, text = `${who} says something of about ${Math.round(sec)} seconds.`;
    return { text, language: 'en', duration: sec, segments: [{ start: 0, end: sec, text }] } as never;
  },
  sink: { segment: (s) => set(s, true), draft: (s) => set(s, false), finalize() {} },
  config: LOW, reconfirmSec: 10, reconfirmIdleMs: 800, reconfirmHoldMs: 1500, onsetGapMs: 5000,
});
let ts = Date.now();
const talk = async (seconds: number, channels = [0, 1]) => {
  for (let f = 0; f < Math.round(seconds * SR / FRAME); f++) {
    for (const ch of channels) lane.feedAudio(ch, ch === 0 ? 'Ada' : 'Lin', speech(ch), ts);
    ts += FRAME_MS; await sleep(FRAME_MS);
  }
};
const shownOf = (who: string) => [...state.values()].filter((s) => s.who === who);

await talk(3);
check('both have a draft on the page', shownOf('Ada').some((s) => !s.completed) && shownOf('Lin').some((s) => !s.completed), JSON.stringify([...state.values()]));
delay = 600;
await talk(1.2);
check('a request of the speaker is on its way', onWay.length > 0 && onWay.every((w) => w()));
const before = asked.filter((w) => w === 'Ada').length, confirmedBefore = confirmed.filter((w) => w === 'Ada').length;
lane.forget(0);
check('their drafts are gone at once, the other person\'s stay', !shownOf('Ada').some((s) => !s.completed) && shownOf('Lin').length > 0);
check('the request on its way is no longer wanted', onWay.every((w) => !w()));
delay = 40;
await talk(3, [1]);
await sleep(2500);
check('nothing more of them is sent or published, the late answer included',
  asked.filter((w) => w === 'Ada').length === before && confirmed.filter((w) => w === 'Ada').length === confirmedBefore
  && !shownOf('Ada').some((s) => !s.completed), JSON.stringify([...state.values()]));
check('the other person goes on', confirmed.includes('Lin'));
onWay = [];
await talk(3, [0]);
await sleep(2500);
check('what they say later, back in, is transcribed again', confirmed.filter((w) => w === 'Ada').length > confirmedBefore && onWay.some((w) => w()));
await talk(1, [0]);
lane.forget(0);
lane.forget(5);                            // a channel nobody spoke on
const sentBefore = asked.length;
await lane.dispose();
check('forgotten at the very end, the final pass sends nothing of them', asked.length === sentBefore, asked.slice(sentBefore).join());

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nforget: all passed');
