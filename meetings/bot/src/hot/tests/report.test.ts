/**
 * hot-report: when audio first flowed, as the hot report carries it. Run: tsx src/hot/tests/report.test.ts
 */
import { audioReport, watchFirstAudio } from '../report.js';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/activity-tap.js';

let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}

check('nothing before the join', JSON.stringify(audioReport(undefined, 5, 10)) === '{}');
check('joined, no audio yet: how long', JSON.stringify(audioReport(1_000, undefined, 61_000)) === '{"no_audio_ms":60000}');
check('audio after the join: how long after', JSON.stringify(audioReport(1_000, 4_500, 99_000)) === '{"audio_ms":3500}');
check('audio before the join was reported: 0', JSON.stringify(audioReport(5_000, 4_000, 9_000)) === '{"audio_ms":0}');

{
  let t = 0;
  const tap = createRemoteAudioActivityTap({ now: () => t });
  tap.ready();
  t = 10; tap.observeRemoteEnergy(0);
  check('a silent frame is not audio, nor is capture becoming ready', tap.snapshot().firstRemoteAudioAt === undefined);
  t = 20; tap.observeRemoteEnergy(0.01);
  t = 30; tap.observeRemoteEnergy(0.02);
  check('the first frame with energy is when audio first flowed', tap.snapshot().firstRemoteAudioAt === 20);
  tap.unavailable(); tap.ready();
  check('… and a capture restart keeps it', tap.snapshot().firstRemoteAudioAt === 20);
}

{
  // a timer the test drives: each tick() is one look
  let tick: () => void = () => {};
  let cleared = false;
  const timers = { setTimer: (fn: () => void) => { tick = fn; return 1; }, clearTimer: () => { cleared = true; } };
  let joined = false, audio: number | undefined, sent = 0;
  const stop = watchFirstAudio({ joined: () => joined, firstAudioAt: () => audio, send: () => { sent++; }, ...timers });
  tick();
  audio = 5; tick();
  check('no send before the bot reported active', sent === 0);
  joined = true; tick();
  check('joined with audio: sent once', sent === 1 && cleared);
  tick(); tick();
  check('… and never again', sent === 1);
  stop();

  let sent2 = 0;
  const stop2 = watchFirstAudio({ joined: () => true, firstAudioAt: () => undefined, send: () => { sent2++; }, ...timers });
  tick();
  stop2();
  tick();
  check('stopped before audio: nothing sent', sent2 === 0);

  const stop3 = watchFirstAudio({ joined: () => true, firstAudioAt: () => 1, send: () => { throw new Error('boom'); }, ...timers });
  let threw = false;
  try { tick(); } catch { threw = true; }
  check('a send that throws is not the bot\'s fault', !threw);
  stop3();
}

console.log(`=== summary: ${passed} passed, ${failed} failed ===`);
if (failed) process.exit(1);
