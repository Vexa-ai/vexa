/**
 * How long a bot may stay in a meeting at most, and the process deadline behind that cap.
 *
 * The cap is a backstop so that no bot lives forever. It is never shorter than the longest configured leave
 * timeout plus a minute, so a specific reason always wins over the cap.
 */
import type { Invocation } from '../config/index.js';

/** The default cap: 4 hours. `BOT_MAX_ACTIVE_MS` (ms) overrides it: the deployment's, a request's own shorter one,
 *  or the launch's hot value (`capture.maxActiveMs`). */
export const DEFAULT_MAX_ACTIVE_MS = 4 * 60 * 60 * 1000;

/** Room after the cap for the engine start and the teardown before the process is ended. */
export const PROCESS_DEADLINE_MARGIN_MS = 30 * 60 * 1000;

/** The cap for a meeting joined through a browser. */
export function deriveMaxActiveMs(
  inv: Invocation,
  everyoneLeftMs: number,
  env: NodeJS.ProcessEnv = process.env,
): number {
  const leave = inv.automaticLeave ?? {};
  const floor = Math.max(everyoneLeftMs, leave.noOneJoinedTimeout ?? 600_000, leave.waitingRoomTimeout ?? 300_000) + 60_000;
  const override = Number(env.BOT_MAX_ACTIVE_MS);
  const cap = Number.isFinite(override) && override > 0 ? override : DEFAULT_MAX_ACTIVE_MS;
  return Math.max(cap, floor);
}

/**
 * The `onActive` hook that arms the process deadline: `maxActiveMs` plus the margin after the meeting turned
 * active, the process exits 1 whatever is still pending, and the control plane ends the session on that exit.
 * Time spent joining does not count. Undefined when there is no cap. The timer never holds the process.
 */
export function processDeadline(
  maxActiveMs: number,
  exit: (code: number) => void = (code) => process.exit(code),
): (() => void) | undefined {
  if (maxActiveMs <= 0) return undefined;
  const deadlineMs = maxActiveMs + PROCESS_DEADLINE_MARGIN_MS;
  return () => {
    setTimeout(() => {
      console.error(`[bot] process deadline ${Math.round(deadlineMs / 60_000)} min after active passed — force exit 1`);
      exit(1);
    }, deadlineMs).unref();
  };
}
