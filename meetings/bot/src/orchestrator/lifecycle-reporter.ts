/**
 * Sends the meeting's status reports (lifecycle.v1): each one legal, in order, stamped once, and with no
 * meeting URL in its text.
 *
 * It holds the current status, so it is the only place that can say whether a transition is legal.
 */
import { redactUrlsIn } from '@vexa/join/url-redaction';
import { type Invocation, type BotStatus, type LifecycleEvent, canTransition, isTerminal } from '../config/index.js';
import type { JoinReport } from './ports.js';
import type { OrchestratorDeps } from './run.js';

export interface LifecycleReporter {
  /** The status last reported. Starts at `joining`. */
  current(): BotStatus;
  /** Whether the waiting room was ever reported. `current()` cannot say it: `needs_help` is reachable from
   *  `joining` too, when a dialog stands in front of the waiting room. */
  lobbyReported(): boolean;
  /** Report a transition. Throws `lifecycle.v1: illegal transition a → b` when the table forbids it. A
   *  terminal event also carries what degraded the meeting and who was in it; a `failed` one, the log tail. */
  emit(status: BotStatus, extra?: Partial<LifecycleEvent>): Promise<void>;
  /** Report the first `joining` and say whether the control plane answered. A sink that cannot tell is
   *  treated as reachable. */
  emitJoining(): Promise<boolean>;
  /** Report `failed` straight to the sink, ignoring delivery failure. For the one case where the channel
   *  that would carry it is the one that is down. */
  emitFailedBestEffort(extra: Partial<LifecycleEvent>): Promise<void>;
  /** The callback handed to the join driver: its reports are queued so they arrive in order, and an
   *  illegal one is logged instead of dropped silently. */
  report: JoinReport;
  /** Resolves when every queued report has been sent. */
  flushed(): Promise<void>;
}

export function createLifecycleReporter(
  inv: Invocation,
  deps: Pick<OrchestratorDeps, 'lifecycle' | 'degraded' | 'retainedContext' | 'logTail' | 'now'>,
): LifecycleReporter {
  const base: { connection_id: string; container_id?: string } = {
    connection_id: inv.connectionId ?? '',
    ...(inv.container_name ? { container_id: inv.container_name } : {}),
  };
  let current: BotStatus = 'joining';
  let lobbyReported = false;
  let queue: Promise<void> = Promise.resolve();
  const eventTime = (): string => deps.now?.() ?? new Date().toISOString();

  const failureLogs = (): { bot_logs?: string[] } => {
    const tail = attempt(deps.logTail);
    return Array.isArray(tail) && tail.length > 0 ? { bot_logs: tail } : {};
  };

  const emit = async (status: BotStatus, extra: Partial<LifecycleEvent> = {}): Promise<void> => {
    if (status !== current && !canTransition(current, status)) {
      throw new Error(`lifecycle.v1: illegal transition ${current} → ${status}`);
    }
    current = status;
    if (status === 'awaiting_admission') lobbyReported = true;
    const terminal = isTerminal(status);
    // What degraded the meeting comes before the event's own fields: its summary `reason` stands only when the
    // event gives none, so a failure or a stop keeps its own reason.
    await deps.lifecycle.emit(redactEvent({
      ...base,
      status,
      timestamp: extra.timestamp ?? eventTime(),
      ...(terminal ? attempt(deps.degraded) ?? {} : {}),
      ...extra,
      ...(status === 'failed' ? failureLogs() : {}),
      ...(terminal ? attempt(deps.retainedContext) ?? {} : {}),
    }));
  };

  return {
    current: () => current,
    lobbyReported: () => lobbyReported,
    emit,
    async emitJoining() {
      const event = redactEvent({ ...base, status: 'joining' as const, timestamp: eventTime() });
      if (deps.lifecycle.emitReachable) return (await deps.lifecycle.emitReachable(event)) === 'reachable';
      await deps.lifecycle.emit(event);
      return true;
    },
    async emitFailedBestEffort(extra) {
      current = 'failed';
      await deps.lifecycle.emit({ ...base, status: 'failed', timestamp: eventTime(), ...extra, ...failureLogs() })
        .catch(() => { /* the channel that would carry this is the one that is down */ });
    },
    report(status, detail) {
      const extra: Partial<LifecycleEvent> = detail?.reason ? { reason: detail.reason } : {};
      queue = queue.then(() => emit(status, extra)).catch((e) => {
        console.error(`[bot] lifecycle report '${status}' rejected: ${String(e)}`);
      });
      return queue;
    },
    flushed: () => queue,
  };
}

/**
 * Redact the URLs in an event's free text (`reason` and `join_evidence.detail`), keeping host, path and
 * meeting id. That text is an error message from somewhere in the join; it becomes the meeting's stored
 * reason, its `last_error` and its webhook, and a quoted meeting URL would carry the passcode there.
 */
export function redactEvent<E extends LifecycleEvent>(ev: E): E {
  const out: E = { ...ev };
  if (typeof out.reason === 'string') out.reason = redactUrlsIn(out.reason);
  if (out.join_evidence && typeof out.join_evidence.detail === 'string') {
    out.join_evidence = { ...out.join_evidence, detail: redactUrlsIn(out.join_evidence.detail) };
  }
  return out;
}

/** What an optional reporter answers, or undefined when it is absent or throws: describing how a meeting
 *  went must never change how it ends. */
function attempt<T>(ask: (() => T | undefined) | undefined): T | undefined {
  try { return ask?.(); } catch { return undefined; }
}
