/**
 * The meeting's lifecycle, as one state machine: join, be admitted, run the engine, end, leave.
 *
 * It depends only on ports, so the whole control flow runs with stand-ins and no browser. Every status it
 * reports is checked against the lifecycle.v1 transition table before it is sent.
 *
 *   joining -> [awaiting_admission <-> needs_help ->] active -> completed
 *   any step may end in `failed`
 */
import type { Invocation, Act, CompletionReason } from '../config/index.js';
import type { Deferred, MeetingResult, OrchestratorDeps, RunOptions } from './run.js';
import { createLifecycleReporter } from './lifecycle-reporter.js';
import { passReachabilityGate } from './reachability-gate.js';
import { joinAndAwaitAdmission } from './join-phase.js';
import { runActivePhase } from './active-phase.js';
import { tearDown, type Deadline } from './teardown.js';

export interface Orchestrator {
  /** Drive the meeting to a terminal status. */
  run(opts?: RunOptions): Promise<MeetingResult>;
  /** acts.v1 entry. Only `leave` belongs to the machine; every other act is handled beside it. */
  handle(act: Act): Promise<void>;
  /** End the meeting from outside, whatever phase it is in. A second call does nothing. `reasonText` rides
   *  on the `completed` event beside the completion reason (a chat stop's `chat_stop:<word>`). */
  stop(reason?: CompletionReason, reasonText?: string): void;
  /** `stop('stopped')` for a process that will be ended at `endBy` (epoch ms), as on a termination signal: the
   *  teardown gives the engine only what is left after the leave and the terminal report. A deadline set while the
   *  teardown already runs cuts its waits the same way. */
  stopBy(endBy: number): void;
  /** The meeting page died under an active bot. Nothing else reports it: the removal watch reads that page,
   *  and the meeting would stay open until the silence rule or the time cap ended it. Before `active` the join
   *  itself throws. A page that dies after the meeting has begun to end changes nothing. */
  crash(text: string): void;
}

/** Build the orchestrator for one meeting. */
export function createOrchestrator(inv: Invocation, deps: OrchestratorDeps): Orchestrator {
  assertRequiredPorts(deps);
  const reporter = createLifecycleReporter(inv, deps);
  const recordingKey = `${inv.platform}/${inv.nativeMeetingId ?? inv.connectionId ?? 'session'}`;

  // Two ways out. Before `active` a stop aborts the join so the request to join is withdrawn; in every phase
  // it ends the session, so a bot admitted just before the stop leaves and reports `completed`.
  const abort = deferred<CompletionReason>();
  const end = deferred<CompletionReason>();
  let stopText: string | undefined;
  let endBy: number | undefined;
  let moved = deferred<void>();
  const deadline: Deadline = { at: () => endBy, moved: () => moved.promise };
  let crashText: string | undefined;
  /** The time on the reporter's clock, as the lifecycle events carry it. */
  const stamp = (): string => deps.now?.() ?? new Date().toISOString();

  async function run(opts: RunOptions = {}): Promise<MeetingResult> {
    const refused = await passReachabilityGate(reporter, deps.reachability, deps.evidence);
    if (refused) return refused;

    // Listen for commands before joining: pub/sub keeps no backlog, and a `leave` sent while the bot waits
    // in the lobby must be heard.
    const unsubscribe = once(deps.acts.subscribe(handle));
    try {
      const failed = await joinAndAwaitAdmission(reporter, deps, abort.promise, () => stopText);
      if (failed) return failed;
      const admittedAt = performance.now();

      const active = await runActivePhase(reporter, deps, end, recordingKey, opts);
      if (active.failed) return active.failed;

      unsubscribe();
      const leftAt = await tearDown(deps, { ...active, pageDied: crashText !== undefined }, recordingKey, deadline);
      // The end is stamped with when the bot left the call, never before its admission nor after the report: the
      // reporter's time now, less how long ago the bot left.
      const nowMs = performance.now();
      const ago = nowMs - Math.min(nowMs, Math.max(admittedAt, leftAt));
      return await reportEnd(active.reason, new Date(Date.parse(stamp()) - ago).toISOString());
    } finally {
      unsubscribe();
    }
  }

  /** The terminal report of a meeting the bot was in. */
  async function reportEnd(reason: CompletionReason, timestamp: string): Promise<MeetingResult> {
    // The bot was in the meeting and what it heard is delivered, so a crashed page completes the run, as it does when
    // the bot's whole workload dies in a meeting (meeting-api's reconcile); `reason` says that the page crashed.
    if (crashText !== undefined) {
      await reporter.emit('completed', { completion_reason: reason, reason: crashText, exit_code: 1, timestamp });
      return { exitCode: 1, status: 'completed', completionReason: reason };
    }
    console.error(`[bot] orchestrator: emitting completed (reason=${reason}, from=${reporter.current()})`);
    try {
      await reporter.emit('completed', { completion_reason: reason, exit_code: 0, timestamp, ...(stopText ? { reason: stopText } : {}) });
      console.error('[bot] orchestrator: completed emitted + flushed');
    } catch (e) {
      console.error(`[bot] orchestrator: completed emit THREW: ${String(e)}`);
      throw e;
    }
    return { exitCode: 0, status: 'completed', completionReason: reason };
  }

  async function handle(act: Act): Promise<void> {
    if (act.action === 'leave') stop('stopped');
  }

  function stop(reason: CompletionReason = 'stopped', reasonText?: string): void {
    if (reasonText) stopText ??= reasonText;
    if (reporter.current() !== 'active') abort.resolve(reason);
    end.resolve(reason);
  }

  function crash(text: string): void {
    if (reporter.current() !== 'active' || end.settled()) return;
    crashText = text;
    end.resolve('left_alone');
  }

  function stopBy(at: number): void {
    if (endBy === undefined || at < endBy) {
      endBy = at;
      const was = moved;
      moved = deferred<void>();
      was.resolve();
    }
    stop('stopped');
  }

  return { run, handle, stop, crash, stopBy };
}

const REQUIRED_PORTS = ['lifecycle', 'join', 'evidence', 'pipeline', 'acts', 'aloneness'] as const;

/** Refuse to start with a port missing, naming it, rather than fail later inside `run()`. */
function assertRequiredPorts(deps: OrchestratorDeps): void {
  for (const name of REQUIRED_PORTS) {
    if (deps[name] == null) throw new Error(`orchestrator: required port '${name}' is missing`);
  }
}

/** Make a promise and its resolver. */
function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let settled = false;
  const promise = new Promise<T>((r) => { resolve = (value) => { settled = true; r(value); }; });
  return { promise, resolve, settled: () => settled };
}

/** Make a release function safe to call twice. */
function once(release: () => void): () => void {
  let released = false;
  return () => {
    if (released) return;
    released = true;
    release();
  };
}
