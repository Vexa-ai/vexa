/**
 * One language may have its own window (`byLanguage`), in both windows: Meet/Zoom's and the shared copy
 * Teams uses. Pins: nothing changes while no language is known or none has its own values; the detected
 * language's values apply from its first answer, the interval included; a language the meeting is set to
 * wins over the detected one; what a language does not name stays everyone's.
 */
import { GmeetCompatibleBuffer } from '@vexa/transcribe-buffer';
import { SpeakerStreamManager } from './speaker-streams.js';

let failed = 0;
const check = (name: string, ok: boolean, detail = '') => { if (!ok) failed++; console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${detail}`}`); };
const { mock } = process.getBuiltinModule('node:test');
mock.timers.enable({ apis: ['setInterval', 'setTimeout', 'Date'], now: 1_800_000_000_000 });
/** The clock moves by hand, so a busy machine changes nothing; what was asked is answered before the next step. */
const wait = async (ms: number) => { mock.timers.tick(ms); for (let i = 0; i < 20; i++) await Promise.resolve(); };
const voice = (sec: number) => Float32Array.from({ length: Math.round(sec * 16000) }, (_, i) => Math.sin(i / 8) * 0.2);

type Window = {
  addSpeaker(id: string, name: string): void; feedAudio(id: string, pcm: Float32Array, atMs?: number): void;
  handleTranscriptionResult(id: string, text: string, end?: number, segments?: undefined, language?: string): boolean;
  onSegmentReady: ((...a: any[]) => void) | null; onSegmentConfirmed: ((...a: any[]) => void) | null; removeSpeaker(id: string): void;
};
const base = { minAudioDuration: 0.1, submitInterval: 0.3, confirmThreshold: 100, maxBufferDuration: 30, idleTimeoutSec: 60 };

/** Speak for `ms`, answering every request with the same text in `language`; how many requests, and confirmed. */
async function talk(w: Window, id: string, ms: number, language?: string): Promise<{ sent: number; confirmed: number }> {
  let sent = 0, confirmed = 0;
  w.onSegmentReady = (key: string) => { sent++; queueMicrotask(() => w.handleTranscriptionResult(key, 'same words here', undefined, undefined, language)); };
  w.onSegmentConfirmed = () => { confirmed++; };
  for (const end = Date.now() + ms; Date.now() < end;) { w.feedAudio(id, voice(0.05)); await wait(25); }
  return { sent, confirmed };
}

for (const [name, make] of [
  ['Meet/Zoom window', (c: object) => new SpeakerStreamManager(c) as unknown as Window],
  ['Teams window', (c: object) => new GmeetCompatibleBuffer(c) as unknown as Window],
] as const) {
  const byLanguage = { en: { submitInterval: 0.05 }, de: { confirmThreshold: 1 } };
  const run = async (c: object, language?: string) => {
    const w = make({ ...base, ...c }); w.addSpeaker('s', 'S');
    const r = await talk(w, 's', 1400, language); w.removeSpeaker('s'); return r;
  };
  const plain = await run({}, 'en');
  check(`${name}: no values of its own, the interval is everyone's`, plain.sent >= 2 && plain.sent <= 5, JSON.stringify(plain));
  const unknown = await run({ byLanguage });
  check(`${name}: no language known yet, everyone's values`, unknown.sent >= 2 && unknown.sent <= 5, JSON.stringify(unknown));
  const other = await run({ byLanguage }, 'ru');
  check(`${name}: another language, everyone's values`, other.sent >= 2 && other.sent <= 5 && other.confirmed === 0, JSON.stringify(other));
  const en = await run({ byLanguage }, 'en');
  check(`${name}: English detected, its interval from the first answer`, en.sent >= 10 && en.confirmed === 0, JSON.stringify(en));
  const de = await run({ byLanguage }, 'de');
  check(`${name}: German names only the threshold: confirmed, at everyone's interval`,
    de.sent >= 2 && de.sent <= 5 && de.confirmed >= 1, JSON.stringify(de));
  const set = await run({ byLanguage, language: () => 'ru' }, 'en');
  check(`${name}: the meeting is set to Russian, English values stay out`, set.sent >= 2 && set.sent <= 5, JSON.stringify(set));
  const pinned = await run({ byLanguage, language: () => 'en-US' }, 'en');
  check(`${name}: the meeting is set to English, its interval from the start`, pinned.sent >= 18, JSON.stringify(pinned));
}
if (failed) { console.error(`language-window: ${failed} FAILED`); process.exit(1); }
console.log('language-window: ok');
process.exit(0);
