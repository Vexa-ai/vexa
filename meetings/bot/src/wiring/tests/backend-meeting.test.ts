/**
 * L2: a backend's meeting is wired by the sound it declares. A sound no lane takes joins nothing, and one person keeps
 * one key. Run: npx tsx src/wiring/tests/backend-meeting.test.ts
 */
import '../../../scripts/test-clock.mjs';
import type { Invocation } from '../../config/index.js';
import type { BackendCapture, MeetingBackend } from '../../sources/port.js';
import { createLanguageControl } from '../../transcription/language.js';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/index.js';
import { wireBackendMeeting } from '../backend-meeting.js';
import type { SessionParts } from '../session.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const nothing = { onAlone: () => () => { /* */ } };

function meeting(sound: unknown, more: Partial<Invocation> = {}) {
  const published: Array<Record<string, unknown>> = [];
  let joined = 0;
  let capture: BackendCapture | undefined;
  const parts = {
    plane: { acts: { subscribe: () => () => { /* */ } }, actAnswers: {} },
    telemetry: { transcript: { publish: async (s: Record<string, unknown>) => { published.push(s); } },
      tapTranscribe: () => async (pcm: Float32Array) => ({ text: 'one two three', language: 'en', duration: pcm.length / 16000,
        segments: [{ start: 0, end: pcm.length / 16000, text: 'one two three' }] }) },
    language: { control: createLanguageControl({}), onAct: async () => { /* */ } },
    health: { deafLane: { watch: (t: unknown) => t }, activity: createRemoteAudioActivityTap(), sttFaults: { record() { /* */ } },
      recordGap() { /* */ }, setEngine() { /* */ }, aloneness: nothing, aloneSilenceWindowMs: 60_000 },
  } as unknown as SessionParts;
  const backend = {
    name: 'invented', sound, channelKey: (c: number) => `channel-${c}`,
    join: { async join() { joined++; return { outcome: 'admitted' }; }, onRemoval: () => () => { /* */ } },
    async startCapture(c: BackendCapture) { capture = c; return async () => { /* */ }; },
  } as unknown as MeetingBackend;
  const inv = { platform: 'teams', meetingUrl: null, botName: 'Vexa', redisUrl: 'redis://test', ...more } as Invocation;
  const session = wireBackendMeeting(inv, {}, parts, backend);
  return { session, published, joins: () => joined, capture: () => capture! };
}

{
  const m = meeting('stereo');
  const verdict = await m.session.join.join(() => { /* */ });
  check('a sound no lane takes is refused before anything joins',
    JSON.stringify(verdict) === '{"outcome":"error","reason":"invented: sound_not_supported"}' && m.joins() === 0, JSON.stringify(verdict));
}
{
  const m = meeting('per_person');
  await m.session.pipeline.start();
  const say = (from: number) => {
    for (let i = 0; i < 100; i++) {
      m.capture().audio(1, undefined, Float32Array.from({ length: 320 }, (_, n) => 0.3 * Math.sin((n + i * 320) / 8)), from + i * 20);
    }
  };
  m.capture().person({ channel: 1, key: 'person-a', name: 'Ada' });
  say(1_000_000);
  m.capture().person({ channel: 1, key: 'person-b', name: 'Ada L' });
  say(1_010_000);
  await m.session.pipeline.stop();
  const keys = new Set(m.published.map((s) => String(s.speaker_key ?? '')).filter(Boolean));
  check('one person keeps one key, whatever is told later',
    keys.size > 0 && [...keys].every((k) => k.includes('person-a')), JSON.stringify([...keys]));
}
{
  // A backend has no chat: a meeting that has to be told first cannot be, so the bot leaves and says why.
  for (const readyFirst of [true, false]) {
    const m = meeting('per_person', { chatNoticeFirst: true });
    const stops: string[][] = [];
    const run = { stop: (kind: string, why?: string) => { stops.push([kind, String(why)]); }, crash: () => { /* */ } };
    if (readyFirst) m.session.onReady?.(run as never);
    await m.session.pipeline.start();
    if (!readyFirst) m.session.onReady?.(run as never);
    check(`told to post its notice first, the bot leaves with chat_notice_not_posted (${readyFirst ? 'stop bound before' : 'stop bound after'} the capture)`,
      JSON.stringify(stops) === '[["stopped","chat_notice_not_posted"]]', JSON.stringify(stops));
    m.capture().audio(1, 'Ada', Float32Array.from({ length: 320 }, (_, n) => 0.3 * Math.sin(n / 8)), 1_000_000);
    await m.session.pipeline.stop();
    check('and nothing of the meeting is transcribed', m.published.length === 0, JSON.stringify(m.published));
  }
  const plain = meeting('per_person');
  const stops: string[] = [];
  plain.session.onReady?.({ stop: (k: string) => { stops.push(k); }, crash: () => { /* */ } } as never);
  await plain.session.pipeline.start();
  await plain.session.pipeline.stop();
  check('without that ask the bot stays', stops.length === 0, JSON.stringify(stops));
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nbackend-meeting: all passed');
