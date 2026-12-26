/**
 * lifecycle.v1 egress ADAPTER — HTTP callback to meeting-api.
 *
 * Implements the `LifecycleSink` port by POSTing each lifecycle.v1 event verbatim to the
 * meeting-api callback URL (`inv.meetingApiCallbackUrl`):
 *   • headers: `content-type: application/json` + (if set) `authorization: Bearer <token>` — the
 *     MeetingToken minted for THIS bot's session (invocation.v1 `token`), the bot's only credential;
 *     meeting-api accepts it for this session's events and no other
 *   • body: the lifecycle.v1 event JSON, as-is (no envelope)
 *
 * L3-testable via an INJECTED `fetchImpl` (defaults to Node 22's native `fetch` — NO new dep).
 * The composition root builds the live adapter; the test injects a recording/failing fake.
 *
 * A failed POST never throws out of `emit`. How long a report is tried depends on what it says:
 *   • a report from inside the meeting waits in a queue and is tried, in order and beside the bot's work,
 *     until meeting-api takes it or refuses it, or the end is reported. `emit` does not wait for it: a
 *     meeting whose row says `joining` while its bot is inside loses the bot at the user's stop;
 *   • the end is tried again, with a growing pause, until meeting-api takes it or refuses it (409, 422) or the
 *     runtime's stop grace (`endBudgetMs`) is spent, and `emit` waits: the process exits after it. Each try is
 *     cut at what is left of the budget, but given at least `END_MIN_TRY_MS`, so the last one can end up to that
 *     much past the budget, and later by the pause and the waiting reports sent before it. An end that never
 *     arrives is recorded by meeting-api's own reconcile (`left_alone`, or `stopped` when a stop was asked). A
 *     termination signal's own deadline ends the process sooner. Each try sends what still waits first, because
 *     meeting-api takes `completed` only from a bot it knows to be in the meeting. Nothing is sent after the end.
 */
import { isTerminal, type LifecycleEvent } from '../config/index.js';
import type { LifecycleSink, PrimaryReachability } from '../orchestrator/ports.js';

/** The minimal fetch shape we depend on (a subset of the WHATWG `fetch`), so the test can
 *  inject a fake without pulling in DOM/undici types. */
export type FetchLike = (
  url: string,
  init: { method: string; headers: Record<string, string>; body: string; signal?: AbortSignal },
) => Promise<{ ok: boolean; status: number }>;

export interface HttpLifecycleSinkOptions {
  /** meeting-api's lifecycle.v1 callback URL (invocation.v1 `meetingApiCallbackUrl`). */
  callbackUrl: string;
  /** SECRET — the session's MeetingToken, sent as `authorization: Bearer` when present. */
  token?: string;
  /** Injected for the L3 test; defaults to Node 22's native global `fetch`. */
  fetchImpl?: FetchLike;
  /** How long (ms) the end is tried: no try starts once the time spent, with the next pause, would pass it, and
   *  each try is cut at what is left of it (at least `END_MIN_TRY_MS`). Default 30 s, the runtime's default stop
   *  grace. */
  endBudgetMs?: number;
  /** At most this many tries of the end, besides `endBudgetMs`. Default: no count, the budget alone. */
  retries?: number;
  /** The first pause (ms) between tries; doubles after each, up to `maxPauseMs`. Default 500ms. */
  backoffMs?: number;
  /** The longest pause between tries of a waiting report. Default 10s. */
  maxPauseMs?: number;
  /** The longest one POST may take. Default 10s. */
  timeoutMs?: number;
  /** The same for the end, whose answer comes only after the transcript is stored and the webhooks are sent.
   *  Default 30s. */
  endTimeoutMs?: number;
  /** Sleep impl (injected so the test runs instantly). Default real setTimeout. */
  sleep?: (ms: number) => Promise<void>;
  /** The least time one try of the end is given. Default `END_MIN_TRY_MS`. */
  endMinTryMs?: number;
  /** Clock (epoch ms) the end's budget is counted on. Injected for the test; default `Date.now`. */
  now?: () => number;
  /** Max attempts for the REACHABILITY probe (`emitReachable`, #530) — a longer bounded budget
   *  than a normal emit so it rides out transient CNI-programming lag, but capped WELL under the
   *  meeting-api `requested` grace. Default 6 (with `reachBackoffMs` 300 ⇒ ≤ ~9.3s total). */
  reachRetries?: number;
  /** Base backoff (ms) for the reachability probe; doubles each retry. Default 300ms. */
  reachBackoffMs?: number;
}

const realSleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

/** How long the end is tried by default: the runtime's default stop grace. */
export const END_BUDGET_MS = 30_000;

/** The least time one try of the end is given, also when the budget is spent. */
export const END_MIN_TRY_MS = 5_000;

/** What one POST came to. `taken`: delivered, or refused for good. `failed`: worth another try, with whether
 *  meeting-api answered at all. */
type Tried = { taken: true } | { taken: false; answered: boolean; error: string };

/** The answers with which meeting-api refuses the report itself: the meeting is past that status, or the body
 *  breaks the contract. The same report gets the same answer again. */
const REFUSED = [409, 422];

/** Build the live HTTP lifecycle sink. */
export function createHttpLifecycleSink(opts: HttpLifecycleSinkOptions): LifecycleSink {
  const {
    callbackUrl,
    token,
    fetchImpl = globalThis.fetch as unknown as FetchLike,
    endBudgetMs = END_BUDGET_MS,
    endMinTryMs = END_MIN_TRY_MS,
    retries,
    backoffMs = 500,
    maxPauseMs = 10_000,
    timeoutMs = 10_000,
    endTimeoutMs = 30_000,
    sleep = realSleep,
    now = Date.now,
    reachRetries = 6,
    reachBackoffMs = 300,
  } = opts;

  const headers: Record<string, string> = { 'content-type': 'application/json' };
  if (token) headers.authorization = `Bearer ${token}`;

  const attempts = retries === undefined ? Infinity : Math.max(1, retries);
  const reachAttempts = Math.max(1, reachRetries);

  /** The reports meeting-api has not taken yet, oldest first. */
  const waiting: LifecycleEvent[] = [];
  let delivery: Promise<void> | undefined;
  let ended = false;
  let cutPause: () => void = () => { /* set below */ };
  const ending = new Promise<void>((resolve) => { cutPause = resolve; });

  const post = (event: LifecycleEvent, withinMs: number): Promise<{ ok: boolean; status: number }> =>
    fetchImpl(callbackUrl, { method: 'POST', headers, body: JSON.stringify(event), signal: AbortSignal.timeout(withinMs) });

  async function tryWaiting(event: LifecycleEvent): Promise<Tried> {
    try {
      const { ok, status } = await post(event, timeoutMs);
      if (!ok && REFUSED.includes(status)) console.error(`[bot] lifecycle.v1 ${event.status} refused: HTTP ${status}`);
      return ok || REFUSED.includes(status) ? { taken: true } : { taken: false, answered: true, error: `HTTP ${status}` };
    } catch (e) {
      return { taken: false, answered: false, error: errorText(e) };
    }
  }

  /** Send what waits, oldest first, until none is left or the end takes over. */
  async function deliverWaiting(): Promise<void> {
    let pause = backoffMs;
    while (waiting.length > 0 && !ended) {
      const tried = await tryWaiting(waiting[0]);
      if (tried.taken) {
        waiting.shift();
        pause = backoffMs;
        continue;
      }
      console.error(`[bot] lifecycle.v1 ${waiting[0].status} POST failed: ${tried.error} (again in ${pause} ms)`);
      await Promise.race([sleep(pause), ending]);
      pause = Math.min(pause * 2, maxPauseMs);
    }
  }

  function enqueue(event: LifecycleEvent): void {
    if (ended) return;
    waiting.push(event);
    delivery ??= deliverWaiting().finally(() => { delivery = undefined; });
  }

  async function emitEnd(event: LifecycleEvent): Promise<void> {
    ended = true;
    cutPause();
    await delivery;     // a POST on its way is waited for, so that it cannot arrive after the end
    let lastErr = 'unknown';
    const startedAt = now();
    let paused = 0;
    let pause = backoffMs;
    let attempt = 1;
    for (;; attempt++) {
      let answered = true;
      while (waiting.length > 0) {
        const tried = await tryWaiting(waiting[0]);
        if (!tried.taken) {
          ({ answered, error: lastErr } = tried);
          break;
        }
        waiting.shift();
      }
      // Time spent: the clock, or the pauses alone where the clock does not move with them.
      const spent = Math.max(now() - startedAt, paused);
      const last = attempt >= attempts || spent + pause > endBudgetMs;
      if (answered || last) {
        try {
          const res = await post(event, Math.min(endTimeoutMs, Math.max(endBudgetMs - spent, endMinTryMs)));
          if (res.ok) return;
          // The same end gets the same answer again: the meeting is past it, or the body breaks the contract.
          if (REFUSED.includes(res.status)) {
            console.error(`[bot] lifecycle.v1 ${event.status} refused: HTTP ${res.status}`);
            return;
          }
          lastErr = `HTTP ${res.status}`;
        } catch (e) {
          lastErr = errorText(e);
        }
      }
      if (last) break;
      await sleep(pause);
      paused += pause;
      pause = Math.min(pause * 2, maxPauseMs);
    }
    console.error(`[bot] lifecycle.v1 ${event.status} POST failed after ${attempt} attempt(s) in ${Math.round(Math.max(now() - startedAt, paused) / 1000)} s: ${lastErr} (giving up)`);
  }

  async function emit(event: LifecycleEvent): Promise<void> {
    if (isTerminal(event.status)) await emitEnd(event);
    else enqueue(event);
  }

  // The reachability gate's first-emit probe (#530). Emits the (joining) event AND reports whether
  // the primary channel is REACHABLE. Any HTTP response — 2xx OR non-2xx — proves the channel is
  // up (P18) and returns `reachable` immediately (near-zero latency on the fast path). Only when
  // EVERY attempt fails at the network layer (no response — the CNI-lag signature) is it
  // `unreachable`. An event meeting-api did not take waits with the others: every later report is refused
  // without its `joining`. Never throws (P14).
  async function emitReachable(event: LifecycleEvent): Promise<PrimaryReachability> {
    let lastErr = 'unknown';
    for (let attempt = 1; attempt <= reachAttempts; attempt++) {
      const tried = await tryWaiting(event);
      if (tried.taken) return 'reachable';
      if (tried.answered) {
        enqueue(event);
        return 'reachable';
      }
      lastErr = tried.error;
      if (attempt < reachAttempts) await sleep(reachBackoffMs * 2 ** (attempt - 1));
    }
    console.error(
      `[bot] lifecycle.v1 ${event.status} reachability probe: primary channel UNREACHABLE after ${reachAttempts} attempt(s): ${lastErr}`,
    );
    enqueue(event);
    return 'unreachable';
  }

  return { emit, emitReachable };
}

function errorText(e: unknown): string {
  return (e as Error)?.message ?? String(e);
}
