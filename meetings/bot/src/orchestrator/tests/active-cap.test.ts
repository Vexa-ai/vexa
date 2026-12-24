/**
 * The longest a bot stays in a meeting: the image's 4 hours, the deployment's value, or the launch's hot one, and the
 * process deadline behind it. Run: npx tsx src/orchestrator/tests/active-cap.test.ts
 */
import type { Invocation } from '../../config/index.js';
import { applyHotConfig } from '../../hot/env.js';
import { deriveMaxActiveMs, PROCESS_DEADLINE_MARGIN_MS, processDeadline } from '../active-cap.js';

const HOUR = 3_600_000;
const SILENCE = 600_000;
let failed = 0;
const check = (name: string, got: unknown, want: unknown) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : `  — ${JSON.stringify(got)}, not ${JSON.stringify(want)}`}`);
  if (!ok) failed++;
};
const inv = (automaticLeave?: Invocation['automaticLeave']) => ({ automaticLeave }) as Invocation;

/** The cap of a launch whose document has these capture settings, on a deployment with this environment. */
function cap(capture?: unknown, env: NodeJS.ProcessEnv = {}, leave?: Invocation['automaticLeave'], silence = SILENCE): number {
  const own = { ...env };
  if (capture !== undefined) own.VEXA_BOT_HOT_CONFIG = JSON.stringify({ schema: 'bot-hot.v1', settings: { capture } });
  applyHotConfig(own, () => {});
  return deriveMaxActiveMs(inv(leave), silence, own);
}

check('no rollout: 4 hours', cap(), 4 * HOUR);
check('a rollout that does not name it: 4 hours', cap({ csrcDeathMs: 30_000 }), 4 * HOUR);
check('the hot value, up to 8 hours', cap({ maxActiveMs: 8 * HOUR }), 8 * HOUR);
check('… and down to 1 hour', cap({ maxActiveMs: HOUR }), HOUR);
check('… over the deployment\'s own', cap({ maxActiveMs: 6 * HOUR }, { BOT_MAX_ACTIVE_MS: String(12 * HOUR) }), 6 * HOUR);
for (const bad of [8 * HOUR + 1, HOUR - 1, 0, -1, '28800000', null, HOUR + 0.5]) {
  check(`${JSON.stringify(bad)} is dropped: today's 4 hours`, cap({ maxActiveMs: bad }), 4 * HOUR);
  check('… or the deployment\'s value', cap({ maxActiveMs: bad }, { BOT_MAX_ACTIVE_MS: String(5 * HOUR) }), 5 * HOUR);
}
check('the deployment\'s value has no bounds of its own: longer', cap(undefined, { BOT_MAX_ACTIVE_MS: String(12 * HOUR) }), 12 * HOUR);
check('… and shorter', cap({ csrcDeathMs: 30_000 }, { BOT_MAX_ACTIVE_MS: '1200000' }), 1_200_000);
check('a request\'s own limit, sent without the hot value, stays', cap({}, { BOT_MAX_ACTIVE_MS: '1200000' }), 1_200_000);
check('never shorter than the leave timers plus a minute',
  cap({ maxActiveMs: HOUR }, {}, { noOneJoinedTimeout: 2 * HOUR }), 2 * HOUR + 60_000);
check('… nor than the silence window plus a minute', cap({ maxActiveMs: HOUR }, {}, undefined, HOUR), HOUR + 60_000);

{
  const real = globalThis.setTimeout;
  const armed: number[] = [];
  const exits: number[] = [];
  let fire = () => {};
  globalThis.setTimeout = ((f: () => void, ms: number) => { armed.push(ms); fire = f; return { unref() {} }; }) as unknown as typeof setTimeout;
  try { processDeadline(cap({ maxActiveMs: 8 * HOUR }), (code) => exits.push(code))!(); } finally { globalThis.setTimeout = real; }
  check('the process deadline follows it: 8.5 hours, within what a timer holds',
    [armed, armed[0] < 2 ** 31 - 1], [[8 * HOUR + PROCESS_DEADLINE_MARGIN_MS], true]);
  fire();
  check('… and ends the process', exits, [1]);
}

console.log(failed ? `\n${failed} FAILED` : '\nall passed');
if (failed) process.exit(1);
