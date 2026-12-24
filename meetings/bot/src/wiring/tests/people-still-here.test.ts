/**
 * When a bot leaves a silent meeting whose page still names people besides it, by the parts a real meeting is wired
 * with: a launch's hot settings are applied to the environment, wireMeetingHealth reads them, and a mocked clock runs
 * the meeting.
 * Run: tsx src/wiring/tests/people-still-here.test.ts
 */
import { mock } from 'node:test';
import type { Invocation } from '../../config/index.js';
import { applyHotConfig, readSettingBounds, settingOk } from '../../hot/env.js';
import { PEOPLE_STILL_HERE_WINDOW_MS, resolvePeopleStillHereWindowMs } from '../../orchestrator/aloneness/index.js';
import { createPeopleStillHereAdapter } from '../../orchestrator/aloneness/people-still-here.js';
import { deriveMaxActiveMs } from '../../orchestrator/index.js';
import { wireMeetingHealth, type MeetingHealth } from '../meeting-health.js';

let failed = 0;
let passed = 0;
const check = (name: string, ok: boolean, detail = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${detail}`}`);
  if (ok) passed++; else failed++;
};

const MINUTE = 60_000;
const STEP = 1_500;                              // the monitor's own poll
const SCAN_EVERY = 5_000;                        // how often the page counts its people
type Scan = { participants: number; named: number; selfSeen: boolean };
type Room = (minute: number, activity: MeetingHealth['activity']) => void;
interface Setup { env?: NodeJS.ProcessEnv; hot?: unknown; everyoneLeftTimeout?: number }

/** Runs one meeting to `untilMin`; when it left and when it restarted capture, in minutes since capture was ready. */
function meeting(platform: string, room: Room, setup: Setup = {}, untilMin = 90) {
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
    const logs = said.flatMap((m) => m.mock.calls.map((c) => String(c.arguments[0])));
    return { left, repairs, faults: JSON.stringify(health.degraded() ?? {}), warned: said[1].mock.callCount(), logs };
  } finally { for (const m of said) m.mock.restore(); mock.timers.reset(); }
}
/** `at` minutes, or the first poll after it. */
const near = (got: number | undefined, at: number): boolean => got !== undefined && got >= at - 1e-6 && got <= at + 0.1;
const expectLeft = (name: string, r: ReturnType<typeof meeting>, at: number, repairs: number[] = []): void =>
  check(name, near(r.left, at) && r.repairs.length === repairs.length && repairs.every((m, i) => near(r.repairs[i], m)),
    `left=${r.left} repairs=${r.repairs}`);

const PEOPLE: Scan = { participants: 2, named: 2, selfSeen: true };
const NOTE_TAKER: Scan = { participants: 1, named: 1, selfSeen: true };
const UNNAMED: Scan = { participants: 2, named: 0, selfSeen: true };
const NOBODY: Scan = { participants: 0, named: 0, selfSeen: true };

/** A room on a mixed lane: the mix delivers frames; sound until `heardUntil` minutes (none when it is negative), then
 *  frames that carry nothing. The page counts `scan(minute)` every 5 s, and stops counting at `scansUntil`. */
const room = (opts: { heardUntil?: number; scan: (m: number) => Scan | null; scansUntil?: number; deaf?: boolean }): Room => {
  let lastScanAt = -Infinity;
  return (m, a) => {
    if (opts.deaf) a.observeStreamPresence?.(2);
    else { a.observeStreamPresence?.(1); a.observeRemoteEnergy(m <= (opts.heardUntil ?? 1) ? 0.02 : 0); }
    const at = m * MINUTE;
    if (at - lastScanAt >= SCAN_EVERY && m < (opts.scansUntil ?? Infinity)) {
      lastScanAt = at;
      const s = opts.scan(m);
      if (s) a.observeRosterScan?.(s);
    }
  };
};
const ON = { BOT_PEOPLE_STILL_HERE_WINDOW_MS: String(30 * MINUTE) };

/** A fresh room each time: a room keeps its own scan clock. */
const silentWithPeople = (): Room => room({ scan: () => PEOPLE });
// off: nothing changes
{
  const rooms: [string, () => Room, number, number[]?][] = [
    ['people shown, silent after minute 1', silentWithPeople, 11],
    ['a note-taker shown, silent after minute 1', () => room({ scan: () => NOTE_TAKER }), 11],
    ['people shown, nobody ever heard', () => room({ heardUntil: -1, scan: () => PEOPLE }), 15],
    ['people shown, the capture deaf', () => room({ deaf: true, scan: () => PEOPLE }), 20, [10]],
    ['nobody shown', () => room({ scan: () => NOBODY }), 11],
  ];
  for (const [name, r, at, repairs] of rooms) {
    expectLeft(`off by default: ${name}, leaves at ${at}`, meeting('teams', r()), at, repairs);
    expectLeft(`off at 0: ${name}, leaves at ${at}`,
      meeting('teams', r(), { env: { BOT_PEOPLE_STILL_HERE_WINDOW_MS: '0' } }), at, repairs);
  }
  check('off, the leave says so', meeting('teams', silentWithPeople()).logs.some((l) => l.includes('people_still_here_window_ms=none')));
}

// on
expectLeft('on: a named person shown holds, and the meeting ends 30 min after the last sound',
  meeting('teams', silentWithPeople(), { env: ON }), 31);
expectLeft('on: another note-taker with a name holds as a person does', meeting('teams', room({ scan: () => NOTE_TAKER }), { env: ON }), 31);
expectLeft('on: nobody ever heard, people shown, ends 30 min after capture was ready',
  meeting('teams', room({ heardUntil: -1, scan: () => PEOPLE }), { env: ON }), 30);
expectLeft('on: the room empties at minute 3, ends at the ordinary 11',
  meeting('teams', room({ scan: (m) => (m < 3 ? PEOPLE : NOBODY) }), { env: ON }), 11);
expectLeft('on: the room empties at minute 20, ends then',
  meeting('teams', room({ scan: (m) => (m < 20 ? PEOPLE : NOBODY) }), { env: ON }), 20);
expectLeft('on: the count stops at minute 2 and goes stale, ends at the ordinary 11',
  meeting('teams', room({ scan: () => PEOPLE, scansUntil: 2 }), { env: ON }), 11);
// The page counts every 6 s here, so its last count before minute 20 is at 19.9, and stale 30 s later.
expectLeft('on: the count stops at minute 20, ends when its last count is 30 s old',
  meeting('teams', room({ scan: () => PEOPLE, scansUntil: 20 }), { env: ON }), 19.9 + 30 / 60);
expectLeft('on: unnamed tiles alone do not hold', meeting('teams', room({ scan: () => UNNAMED }), { env: ON }), 11);
expectLeft('on: no count at all does not hold', meeting('teams', room({ scan: () => null }), { env: ON }), 11);
const deaf = meeting('teams', room({ deaf: true, scan: () => PEOPLE }), { env: ON });
expectLeft('on: a deaf capture with people shown still has its one repair at 10 and ends at 20', deaf, 20, [10]);
check('… and that leave is reported as a capture fault', deaf.faults.includes('capture_fault'), deaf.faults);
expectLeft('on: speech at minute 25 counts the 30 min again', meeting('teams',
  (m, a) => room({ heardUntil: m >= 25 && m <= 25.5 ? 99 : 1, scan: () => PEOPLE })(m, a), { env: ON }), 55.5);
for (const own of [5, 25]) expectLeft(`on: the caller's own ${own} min win`,
  meeting('teams', silentWithPeople(), { env: ON, everyoneLeftTimeout: own * MINUTE }), 1 + own);
expectLeft('on: a deployment silence window longer than the value still decides',
  meeting('teams', silentWithPeople(), { env: { ...ON, BOT_ALONE_SILENCE_WINDOW_MS: String(40 * MINUTE) } }), 41);
check('on, the leave says the value', meeting('teams', silentWithPeople(), { env: ON }).logs
  .some((l) => l.includes(`people_still_here_window_ms=${30 * MINUTE}`)));

// Google Meet: no mix and no stream reports; a channel delivers frames only while somebody sounds.
{
  const meetRoom = (scan: (m: number) => Scan | null): Room => {
    let lastScanAt = -Infinity;
    return (m, a) => {
      if (m <= 1) a.observeRemoteEnergy(0.02);
      if (m * MINUTE - lastScanAt < SCAN_EVERY) return;
      lastScanAt = m * MINUTE;
      const s = scan(m);
      if (s) a.observeRosterScan?.(s);
    };
  };
  const tiles = (count: Scan) => meetRoom(() => count);
  expectLeft('google_meet off: named tiles, silent after minute 1, leaves at 11', meeting('google_meet', tiles(PEOPLE)), 11);
  expectLeft('google_meet on: named tiles hold, and the meeting ends 30 min after the last sound',
    meeting('google_meet', tiles(PEOPLE), { env: ON }), 31);
  expectLeft('google_meet on: another note-taker\'s named tile holds', meeting('google_meet', tiles(NOTE_TAKER), { env: ON }), 31);
  expectLeft('google_meet on: unnamed tiles alone do not hold', meeting('google_meet', tiles(UNNAMED), { env: ON }), 11);
  expectLeft('google_meet on: the room empties at minute 3, ends at 11',
    meeting('google_meet', meetRoom((m) => (m < 3 ? PEOPLE : NOBODY)), { env: ON }), 11);
  expectLeft('google_meet on: the tiles stop being counted at minute 2, ends at 11',
    meeting('google_meet', meetRoom((m) => (m < 2 ? PEOPLE : null)), { env: ON }), 11);
  expectLeft('google_meet on: the caller\'s own 5 min win', meeting('google_meet', tiles(PEOPLE), { env: ON, everyoneLeftTimeout: 5 * MINUTE }), 6);
}

// the setting
expectLeft('a launch\'s value is used', meeting('teams', silentWithPeople(), { hot: { peopleStillHereWindowMs: 20 * MINUTE } }), 21);
expectLeft('a launch\'s value goes over the deployment\'s',
  meeting('teams', silentWithPeople(), { env: ON, hot: { peopleStillHereWindowMs: 20 * MINUTE } }), 21);
expectLeft('a launch\'s 0 switches the deployment\'s off', meeting('teams', silentWithPeople(), { env: ON, hot: { peopleStillHereWindowMs: 0 } }), 11);
expectLeft('a launch\'s value above the table leaves the deployment\'s',
  meeting('teams', silentWithPeople(), { env: ON, hot: { peopleStillHereWindowMs: 7_200_001 } }), 31);
expectLeft('a launch\'s value under 10 min is refused by the table and leaves the deployment\'s',
  meeting('teams', silentWithPeople(), { env: ON, hot: { peopleStillHereWindowMs: 5 * MINUTE } }), 31);
for (const bad of ['nope', '599999', '7200001', '1800000.5', '-1', 'Infinity']) {
  const r = meeting('teams', silentWithPeople(), { env: { BOT_PEOPLE_STILL_HERE_WINDOW_MS: bad } });
  expectLeft(`BOT_PEOPLE_STILL_HERE_WINDOW_MS=${JSON.stringify(bad)} keeps it off`, r, 11);
  check('… and a bad value is said', r.warned === 1, String(r.warned));
}
for (const quiet of ['', ' ', '0']) {
  check(`BOT_PEOPLE_STILL_HERE_WINDOW_MS=${JSON.stringify(quiet)} is off and says nothing`,
    meeting('teams', silentWithPeople(), { env: { BOT_PEOPLE_STILL_HERE_WINDOW_MS: quiet } }).warned === 0);
}
check('the lower bound is taken', resolvePeopleStillHereWindowMs(undefined, 10 * MINUTE, { BOT_PEOPLE_STILL_HERE_WINDOW_MS: '600000' }) === 600_000);
expectLeft('the upper bound is taken',
  meeting('teams', silentWithPeople(), { env: { BOT_PEOPLE_STILL_HERE_WINDOW_MS: '7200000' } }, 200), 121);

// the rule alone
{
  const rule = createPeopleStillHereAdapter(30 * MINUTE);
  const fresh = { available: true, firstReadyAt: 0, lastRemoteAudioAt: 0, othersSince: 0, rosterObservedAt: 11 * MINUTE };
  check('the rule holds a fresh named count inside its time', rule.evaluate(fresh, 11 * MINUTE, 10 * MINUTE) === 'not-alone');
  check('… and has no say at its time', rule.evaluate({ ...fresh, rosterObservedAt: 30 * MINUTE }, 30 * MINUTE, 10 * MINUTE) === 'alone');
  check('… nor while capture is unavailable', rule.evaluate({ ...fresh, available: false }, 11 * MINUTE, 10 * MINUTE) === 'alone');
  check('… nor on a count 31 s old', rule.evaluate(fresh, 11 * MINUTE + 31_000, 10 * MINUTE) === 'alone');
  check('… and a sounding source is a sound', rule.evaluate({ ...fresh, lastRemoteSourceAt: 5 * MINUTE, rosterObservedAt: 34 * MINUTE },
    34 * MINUTE, 10 * MINUTE) === 'not-alone');
}

// the longest time in a meeting
const cap = (env: NodeJS.ProcessEnv): number => {
  const log = mock.method(console, 'log', () => {});
  const inv = { platform: 'teams', botName: 'b' } as unknown as Invocation;
  const health = wireMeetingHealth(inv, env);
  health.stop(); log.mock.restore();
  return deriveMaxActiveMs(inv, health.aloneSilenceWindowMs, env) / MINUTE;
};
const caps = [cap({}), cap({ BOT_PEOPLE_STILL_HERE_WINDOW_MS: '7200000' })];
check('the rule neither lengthens nor shortens the longest time in a meeting', caps.join() === '240,240', caps.join());

const row = readSettingBounds().capture.peopleStillHereWindowMs;
check('the table holds the code\'s default and bounds, 0 as off, and the setting is hot',
  row.env === 'BOT_PEOPLE_STILL_HERE_WINDOW_MS' && row.type === 'int' && row.default === PEOPLE_STILL_HERE_WINDOW_MS.default
  && row.off === 0 && row.min === PEOPLE_STILL_HERE_WINDOW_MS.min && row.max === PEOPLE_STILL_HERE_WINDOW_MS.max
  && !('hot' in row), JSON.stringify(row));
check('the table takes 0 and the bounds, and refuses between and past them',
  [0, 600_000, 7_200_000].every((v) => settingOk(row, v)) && [-1, 1, 599_999, 7_200_001, 0.5].every((v) => !settingOk(row, v)));

console.log(failed ? `\n❌ people still here: ${failed} failed, ${passed} passed` : `\n✅ people still here: ${passed} passed`);
process.exit(failed ? 1 : 0);
