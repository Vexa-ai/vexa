/**
 * When a bot leaves an empty meeting, by the parts a real meeting is wired with: a launch's hot settings are applied to
 * the environment, wireMeetingHealth reads them, and a mocked clock runs the meeting.
 * Run: tsx src/wiring/tests/never-heard.test.ts
 */
import { mock } from 'node:test';
import type { CompletionReason, Invocation } from '../../config/index.js';
import type { LifecycleReporter } from '../../orchestrator/lifecycle-reporter.js';
import type { JoinDriver } from '../../orchestrator/ports.js';
import type { Deferred } from '../../orchestrator/run.js';
import { applyHotConfig, readSettingBounds } from '../../hot/env.js';
import { NEVER_HEARD_WINDOW_MS } from '../../orchestrator/aloneness/index.js';
import { deriveMaxActiveMs } from '../../orchestrator/index.js';
import { runActivePhase } from '../../orchestrator/active-phase.js';
import { noopPipeline } from '../../orchestrator/tests/test-doubles.js';
import { wireMeetingHealth, type MeetingHealth } from '../meeting-health.js';

let failed = 0;
const check = (name: string, ok: boolean, detail = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${detail}`}`);
  if (!ok) failed++;
};

const MINUTE = 60_000;
const STEP = 1_500;                              // the monitor's own poll
type Room = (minute: number, activity: MeetingHealth['activity']) => void;
interface Setup { env?: NodeJS.ProcessEnv; hot?: unknown; everyoneLeftTimeout?: number }

/** Runs one meeting to `untilMin`; when it left and when it restarted capture, in minutes since capture was ready. */
function meeting(platform: string, room: Room, setup: Setup = {}, untilMin = 60) {
  mock.timers.enable({ apis: ['Date', 'setInterval'], now: 1_000_000 });
  const said = (['log', 'warn', 'error'] as const).map((m) => mock.method(console, m, () => {}));
  try {
    const env: NodeJS.ProcessEnv = { ...setup.env };
    if (setup.hot) {
      env.VEXA_BOT_HOT_CONFIG = JSON.stringify({ schema: 'bot-hot.v1', settings: { capture: setup.hot } });
      applyHotConfig(env, () => {});
    }
    const inv = { platform, botName: 'b', transcribeEnabled: false,
      automaticLeave: { everyoneLeftTimeout: setup.everyoneLeftTimeout } } as unknown as Invocation;
    const health = wireMeetingHealth(inv, env);
    const start = Date.now(), minute = (): number => (Date.now() - start) / MINUTE;
    let left: number | undefined;
    const repairs: number[] = [];
    health.setCaptureRepair(() => { repairs.push(minute()); health.activity.ready(); });
    health.activity.ready();
    const stop = health.aloneness.onAlone(() => { left = minute(); });
    while (left === undefined && minute() < untilMin) {
      room(minute(), health.activity);
      mock.timers.tick(STEP);
    }
    stop(); health.stop();
    return { left, repairs, faults: JSON.stringify(health.degraded() ?? {}), warned: said[1].mock.callCount() };
  } finally { for (const m of said) m.mock.restore(); mock.timers.reset(); }
}
/** `at` minutes, or the first poll after it. */
const near = (got: number | undefined, at: number): boolean => got !== undefined && got >= at - 1e-6 && got <= at + 0.1;
const expectLeft = (name: string, r: ReturnType<typeof meeting>, at: number, repairs: number[] = []): void =>
  check(name, near(r.left, at) && r.repairs.length === repairs.length && repairs.every((m, i) => near(r.repairs[i], m)),
    `left=${r.left} repairs=${r.repairs}`);

const empty: Room = (_m, a) => a.observeStreamPresence?.(0);
const quiet: Room = (_m, a) => a.observeStreamPresence?.(1, true);
const deaf: Room = (_m, a) => a.observeStreamPresence?.(2);
const speaks = (from: number, to: number, before: Room, after: Room): Room => (m, a) => {
  if (m < from) return before(m, a);
  if (m > to) return after(m, a);
  a.observeStreamPresence?.(1); a.observeRemoteEnergy(0.02);
};

for (const platform of ['zoom', 'teams', 'jitsi']) {
  // 1. nobody was ever heard
  expectLeft(`${platform}: no stream ever, leaves at 15 min`, meeting(platform, empty), 15);
  expectLeft(`${platform}: a stream proven quiet, leaves at 15 min`, meeting(platform, quiet), 15);
  expectLeft(`${platform}: frames without energy are nobody heard, leaves at 15 min`,
    meeting(platform, (_m, a) => { a.observeStreamPresence?.(1); a.observeRemoteEnergy(0); }), 15);
  let restarted = false;
  expectLeft(`${platform}: a capture restart at 8 min does not start the count again`, meeting(platform, (m, a) => {
    if (m >= 8 && !restarted) { restarted = true; a.unavailable(); a.ready(); }
    empty(m, a);
  }), 15);
  // 2. streams connected, no frame at all
  const d = meeting(platform, deaf);
  expectLeft(`${platform}: connected and deaf, one repair at 10 min and the leave at 20`, d, 20, [10]);
  check(`${platform}: … and the leave is reported as a capture fault`, d.faults.includes('capture_fault'), d.faults);
  expectLeft(`${platform}: … at 20 also when the never-heard wait is an hour`,
    meeting(platform, deaf, { hot: { neverHeardWindowMs: 60 * MINUTE } }), 20, [10]);
  expectLeft(`${platform}: streams that vanish at 11 min, leaves at 15`,
    meeting(platform, (m, a) => (m < 11 ? deaf : empty)(m, a)), 15, [10]);
  const late = meeting(platform, (m, a) => (m < 17 ? deaf : empty)(m, a));
  check(`${platform}: streams that vanish at 17 min, leaves then and not before`,
    late.left !== undefined && late.left >= 17 && late.left <= 17.6, `left=${late.left}`);
  // 3. somebody was heard
  expectLeft(`${platform}: heard until minute 2, then everybody left, leaves at 12`, meeting(platform, speaks(1, 2, empty, empty)), 12);
  expectLeft(`${platform}: heard until minute 2, then silence, leaves at 12`, meeting(platform, speaks(1, 2, empty, quiet)), 12);
  expectLeft(`${platform}: first heard at 14 min, until 14.5, leaves at 24.5`, meeting(platform, speaks(14, 14.5, empty, empty)), 24.5);
  let named = false;
  expectLeft(`${platform}: a source named as sounding at the start is somebody, leaves at 10`, meeting(platform, (m, a) => {
    if (!named) { named = true; a.observeRemoteSource?.(); }
    empty(m, a);
  }), 10);

  // the setting
  expectLeft(`${platform}: a launch's value is used`, meeting(platform, empty, { hot: { neverHeardWindowMs: 20 * MINUTE } }), 20);
  expectLeft(`${platform}: a launch's value goes over the deployment's`,
    meeting(platform, empty, { hot: { neverHeardWindowMs: 12 * MINUTE }, env: { BOT_NEVER_HEARD_WINDOW_MS: '1800000' } }), 12);
  expectLeft(`${platform}: a launch's value out of bounds leaves the deployment's`,
    meeting(platform, empty, { hot: { neverHeardWindowMs: 5 * MINUTE }, env: { BOT_NEVER_HEARD_WINDOW_MS: '1800000' } }), 30);
}
for (const platform of ['google_meet', 'nextcloud_talk', 'vexa_call']) {
  expectLeft(`${platform}: unchanged, leaves at 10 min whatever the setting`,
    meeting(platform, () => {}, { env: { BOT_NEVER_HEARD_WINDOW_MS: '1800000' } }), 10);
}

// the environment, read without a launch's check
for (const bad of ['', ' ', 'nope', '599999', '14400001', '900000.5', '-1', 'Infinity']) {
  const r = meeting('zoom', empty, { env: { BOT_NEVER_HEARD_WINDOW_MS: bad } });
  expectLeft(`BOT_NEVER_HEARD_WINDOW_MS=${JSON.stringify(bad)} gives 15 min`, r, 15);
  check('… and a bad value is said', r.warned === (bad.trim() ? 1 : 0), String(r.warned));
}
expectLeft('the lower bound is taken', meeting('zoom', empty, { env: { BOT_NEVER_HEARD_WINDOW_MS: '600000' } }), 10);
expectLeft('the upper bound is taken', meeting('zoom', empty, { env: { BOT_NEVER_HEARD_WINDOW_MS: '14400000' } }, 300), 240);

// which value wins
for (const own of [5, 25]) expectLeft(`the caller's own ${own} min win over the setting`,
  meeting('teams', empty, { everyoneLeftTimeout: own * MINUTE, hot: { neverHeardWindowMs: 20 * MINUTE } }), own);
expectLeft('a deployment window of 30 min is not made shorter',
  meeting('teams', empty, { env: { BOT_ALONE_SILENCE_WINDOW_MS: '1800000' } }), 30);
expectLeft('a deployment window of 5 min leaves the 15',
  meeting('teams', empty, { env: { BOT_ALONE_SILENCE_WINDOW_MS: '300000' } }), 15);

// the longest time in a meeting
const cap = (env: NodeJS.ProcessEnv): number => {
  const log = mock.method(console, 'log', () => {});
  const inv = { platform: 'zoom', botName: 'b' } as unknown as Invocation;
  const health = wireMeetingHealth(inv, env);
  health.stop(); log.mock.restore();
  return deriveMaxActiveMs(inv, health.aloneSilenceWindowMs, env) / MINUTE;
};
const caps = [cap({}), cap({ BOT_NEVER_HEARD_WINDOW_MS: '14400000' }),
  cap({ BOT_NEVER_HEARD_WINDOW_MS: '14400000', BOT_MAX_ACTIVE_MS: '3600000' })];
check('the never-heard wait neither lengthens nor shortens the longest time in a meeting', caps.join() === '240,240,60', caps.join());

/** Why an empty Zoom meeting ended and after how many minutes, with the cap and the never-heard wait both armed. */
async function ending(capture: unknown): Promise<string> {
  mock.timers.enable({ apis: ['Date', 'setInterval', 'setTimeout'], now: 1_000_000 });
  const log = mock.method(console, 'log', () => {});
  try {
    const env: NodeJS.ProcessEnv = { VEXA_BOT_HOT_CONFIG: JSON.stringify({ schema: 'bot-hot.v1', settings: { capture } }) };
    applyHotConfig(env, () => {});
    const inv = { platform: 'zoom', botName: 'b' } as unknown as Invocation;
    const health = wireMeetingHealth(inv, env);
    let resolve!: (reason: CompletionReason) => void;
    let settled = false;
    const promise = new Promise<CompletionReason>((r) => { resolve = (reason) => { settled = true; r(reason); }; });
    const end: Deferred<CompletionReason> = { promise, resolve, settled: () => settled };
    const start = Date.now();
    let ended: string | undefined;
    const phase = runActivePhase(
      { emit: async () => {} } as unknown as LifecycleReporter,
      { join: { onRemoval: () => () => {} } as unknown as JoinDriver, pipeline: noopPipeline(), aloneness: health.aloneness },
      end, 'key',
      { maxActiveMs: deriveMaxActiveMs(inv, health.aloneSilenceWindowMs, env) },
    ).then((r) => {
      if (!r.failed) { ended = `${r.reason} at ${Math.round((Date.now() - start) / MINUTE)}`; r.release(); }
    });
    health.activity.ready();
    for (let i = 0; i < 5; i++) await Promise.resolve();                    // the engine started, aloneness is watched
    while (ended === undefined && Date.now() - start < 300 * MINUTE) {
      health.activity.observeStreamPresence?.(0);
      mock.timers.tick(STEP);
      for (let i = 0; i < 5; i++) await Promise.resolve();
    }
    if (ended !== undefined) await phase;
    health.stop();
    return ended ?? 'never';
  } finally { log.mock.restore(); mock.timers.reset(); }
}
const HOUR = 60 * MINUTE;
for (const [name, capture, want] of [
  ['a cap shorter than the never-heard wait ends the meeting first', { maxActiveMs: HOUR, neverHeardWindowMs: 2 * HOUR }, 'max_bot_time_exceeded at 60'],
  ['a cap longer than it does not', { maxActiveMs: 3 * HOUR, neverHeardWindowMs: 2 * HOUR }, 'left_alone at 120'],
] as const) {
  const got = await ending(capture);
  check(name, got === want, got);
}

const row = readSettingBounds().capture.neverHeardWindowMs;
check('the table and the code hold the same default and bounds, and the setting is hot',
  row.env === 'BOT_NEVER_HEARD_WINDOW_MS' && row.type === 'int' && row.default === NEVER_HEARD_WINDOW_MS.default
  && row.min === NEVER_HEARD_WINDOW_MS.min && row.max === NEVER_HEARD_WINDOW_MS.max && !('hot' in row), JSON.stringify(row));

console.log(failed ? `\n❌ never heard: ${failed} failed` : '\n✅ never heard: every row of the table, and the setting');
process.exit(failed ? 1 : 0);
