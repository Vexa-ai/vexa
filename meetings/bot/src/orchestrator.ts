/**
 * The meeting bot's lifecycle STATE MACHINE — the orchestrator core.
 *
 * Depends ONLY on ports (JoinDriver, Pipeline, ActsSource, RecordingSink) + the contract
 * sinks (LifecycleSink, TranscriptSink) — no Playwright, no redis, no browser. So the
 * whole control flow is unit-testable offline (L2): inject fakes and assert the emitted
 * lifecycle.v1 sequence conforms to the schema + state machine.
 *
 *   joining ─► [join driver: awaiting_admission ◄─(needs_help)─► active] ─► pipeline.start
 *           ─► subscribe acts ─► await end ─► leave ─► completed
 *
 * End signals while active: an acts.v1 `leave` (→ stopped), host removal (→ evicted), or a
 * timeout (→ left_alone / max_bot_time_exceeded). Any failure short-circuits to `failed`
 * with the right failure_stage + completion_reason. Every transition is guarded by
 * `canTransition` — an illegal emit is a contract violation that throws.
 */
import type { Invocation } from './config.js';
import {
  type BotStatus,
  type CompletionReason,
  type LifecycleEvent,
  type Act,
  canTransition,
  isTerminal,
} from './contracts.js';
import { buildJoinEvidence } from './join-evidence.js';
import { redactUrlsIn } from '@vexa/join/url-redaction';
import type {
  JoinDriver,
  JoinReport,
  JoinOutcome,
  JoinResult,
  JoinSignals,
  Pipeline,
  LifecycleSink,
  ActsSource,
  AlonenessSource,
  RecordingSink,
  ControlPlaneProbe,
} from './ports.js';

export interface OrchestratorDeps {
  lifecycle: LifecycleSink;
  join: JoinDriver;
  pipeline: Pipeline;
  acts: ActsSource;
  aloneness: AlonenessSource;
  /** Optional — recording is gated by invocation.recordingEnabled; the core only closes it. */
  recording?: RecordingSink;
  /** Optional (#530) — the SECONDARY control-plane channel probe (redis), consulted only when
   *  the first `joining` emit is unreachable on the primary channel. ABSENT ⇒ the secondary is
   *  treated as reachable (conservative: never abort on an un-probeable channel), so the gate
   *  never turns a missing probe into a join refusal. */
  reachability?: ControlPlaneProbe;
  /** Optional — what DEGRADED the meeting without ending it (today: STT refusing every chunk).
   *  Consulted once, when a TERMINAL event is built, and merged onto it. A meeting whose STT
   *  backend was dead used to reach `completed` indistinguishable from a silent room: the faults
   *  were typed and attributed all the way to the composition root and then died in a
   *  console.error, so the emptiest possible transcript arrived with no reason attached (the #807
   *  shape). Rides lifecycle.v1 exactly as `infra_fault` does — the contract is
   *  additionalProperties:true, so this is additive.
   *  Returns `undefined` when nothing degraded. MUST NOT throw. */
  degraded?: () => Record<string, unknown> | undefined;
  /** Optional — who was in the meeting and when they were shown speaking (retained-context.ts).
   *  Consulted once, when a TERMINAL event is built. A fault in it never changes the exit path. */
  retainedContext?: () => Pick<LifecycleEvent, 'retained_context'> | undefined;
  /** The cluster node this pod runs on (VEXA_NODE_NAME). Rides every pre-active `join_evidence`, so
   *  the control plane can place a retry on another node. Empty/absent ⇒ not reported. */
  nodeName?: string;
  /** Upload ONE join-failure screenshot and resolve with its stored key (join-screenshot.ts).
   *  Consulted on a failed join (not admitted, or the join threw) before the terminal report.
   *  MUST NOT throw and must settle quickly — it delays the terminal by at most its own bound. */
  failureScreenshot?: () => Promise<string | undefined>;
  /** Optional — the bot's own recent console lines, read once when a `failed` terminal is built and
   *  attached as lifecycle.v1 `bot_logs`. FAILURE ONLY: a clean `completed` carries no tail.
   *  Returns `undefined`/`[]` when there is nothing to carry. MUST NOT throw. */
  logTail?: () => string[] | undefined;
  /** Producer clock for lifecycle facts. Injected by tests; each logical event is stamped once
   *  before the lifecycle adapter performs any HTTP retry. */
  now?: () => string;
}

/** The dedicated non-zero exit code for a pre-join control-plane-unreachable abort (#530). On
 *  k8s each bot is a bare Pod (`--restart=Never`, `k8s_backend.py`) — the terminal exit code IS
 *  the attributable signal an operator reads in one `kubectl describe`, distinct from a real
 *  join failure (exit 1). */
export const CONTROL_PLANE_UNREACHABLE_EXIT = 3;

/** The longest the teardown waits for the engine to stop (ms). The engine's own transcription stop
 *  budget is shorter; this bound only cuts a stop that never settles. */
export const PIPELINE_STOP_BOUND_MS = 60_000;

/** The infra-fault tag / reason-text discriminator for the control-plane-unreachable terminal
 *  (#530). NOT a lifecycle.v1 CompletionReason — the sealed enum stays untouched; attribution
 *  rides `failure_stage:"requested"` + `infra_fault` + this text + exit 3 (the C2 fork-4
 *  no-seal-bump path: existing reason + liberal reason-text, LifecycleEvent additionalProperties:true). */
export const CONTROL_PLANE_UNREACHABLE = 'control_plane_unreachable';

export interface MeetingResult {
  exitCode: number;
  status: BotStatus;
  completionReason?: CompletionReason;
}

/** Normalize a driver's join return — a bare `JoinOutcome` or a `JoinResult` — into `{ outcome,
 *  reason? }` so the orchestrator has ONE shape to reason about (and the reason text, when the
 *  driver supplied one, survives to the terminal lifecycle row). */
function normalizeJoin(r: JoinOutcome | JoinResult): JoinResult {
  return typeof r === 'string' ? { outcome: r } : r;
}

/**
 * The `join_evidence` block for a pre-active terminal (#1059, #1058) — WHAT failed, WHO it belongs
 * to, the stage timings, and the platform's own signal.
 *
 * WRAPPED, not trusted. `buildJoinEvidence` is already total, and this wraps it again because the
 * guarantee has to hold at the call site too: a fault in DESCRIBING a failed run must never change
 * how that run ends. The worst case here is a terminal event without the evidence block — exactly
 * what production emitted before this existed — and never a different terminal, a delayed one, or
 * a throw out of an exit path.
 */
function joinEvidenceFor(
  outcome: Exclude<JoinOutcome, 'admitted'> | 'stopped',
  stage: 'requested' | 'joining' | 'awaiting_admission',
  signals: JoinSignals | undefined,
  detail: string | undefined,
): Partial<LifecycleEvent> {
  try {
    const evidence = buildJoinEvidence(outcome, stage, {
      ...(signals ?? {}),
      ...(detail !== undefined ? { detail } : {}),
    });
    return evidence ? { join_evidence: evidence } : {};
  } catch {
    return {};
  }
}

/** Add what this ATTEMPT was — its node, and the stored screenshot of the screen it ended on — to a
 *  pre-active terminal's evidence. Additive; with no evidence block there is nothing to add to. */
function withAttempt(out: Partial<LifecycleEvent>, node: string | undefined,
                     screenshotKey?: string): Partial<LifecycleEvent> {
  if (!out.join_evidence) return out;
  const ev = { ...out.join_evidence };
  if (node) ev.node = node;
  if (screenshotKey) ev.screenshot_key = screenshotKey;
  return { ...out, join_evidence: ev };
}

/** The join-failure screenshot's key, or undefined. Never throws, whatever the dep does. */
async function failureShot(deps: OrchestratorDeps): Promise<string | undefined> {
  try {
    return await deps.failureScreenshot?.();
  } catch {
    return undefined;
  }
}

/** Ask the driver for the signals it gathered, on the paths where no `JoinResult` came back (a raw
 *  throw, or a pre-active abort). Optional + best-effort: a driver without it, or one that throws
 *  from it, simply yields a less precise classification. */
function driverSignals(join: JoinDriver): JoinSignals | undefined {
  try {
    return join.lastSignals?.();
  } catch {
    return undefined;
  }
}

/** Map a non-admitted join verdict to the terminal completion_reason. */
const OUTCOME_FAIL: Record<Exclude<JoinOutcome, 'admitted'>, CompletionReason> = {
  rejected: 'awaiting_admission_rejected',
  timeout: 'awaiting_admission_timeout',
  blocked: 'join_failure',
  auth_missing: 'auth_session_missing',
  not_found: 'meeting_not_found',
  error: 'join_failure',
};

export interface RunOptions {
  /** A hard cap on the active phase (ms). Resolves the run with max_bot_time_exceeded.
   *  Defaults to off (0) — the live composition root derives it from automaticLeave. */
  maxActiveMs?: number;
  /** Called once, when the session enters the active phase (as the cap is armed). The composition
   *  root arms its process deadline here, so no admission or lobby wait counts against it. */
  onActive?: () => void;
}

/** Required ports — missing any of these used to surface as a raw TypeError deep in `run()`. */
const REQUIRED_PORTS = ['lifecycle', 'join', 'pipeline', 'acts', 'aloneness'] as const;

function assertRequiredPorts(deps: OrchestratorDeps): void {
  for (const name of REQUIRED_PORTS) {
    if (deps[name] == null) {
      throw new Error(`orchestrator: required port '${name}' is missing`);
    }
  }
}

/**
 * Build the meeting orchestrator. Returns `run()` (drives the machine to a terminal state)
 * and `handle(act)` (the acts.v1 entrypoint the ActsSource adapter — or a test — feeds).
 */
/**
 * A lifecycle event's free text — `reason` and `join_evidence.detail` — is an error message from
 * somewhere in the join, and it becomes the meeting's stored reason, its `last_error` and its
 * webhook. A message that quotes the meeting URL would carry the passcode into all of them, so the
 * URLs in it are redacted (host, path and meeting id kept) on the way out.
 */
export function redactEvent<E extends LifecycleEvent>(ev: E): E {
  const out: E = { ...ev };
  if (typeof out.reason === 'string') out.reason = redactUrlsIn(out.reason);
  if (out.join_evidence && typeof out.join_evidence.detail === 'string') {
    out.join_evidence = { ...out.join_evidence, detail: redactUrlsIn(out.join_evidence.detail) };
  }
  return out;
}

export function createOrchestrator(inv: Invocation, deps: OrchestratorDeps) {
  assertRequiredPorts(deps);
  const base: { connection_id: string; container_id?: string } = {
    connection_id: inv.connectionId ?? '',
    ...(inv.container_name ? { container_id: inv.container_name } : {}),
  };
  const recordingKey = `${inv.platform}/${inv.nativeMeetingId ?? inv.connectionId ?? 'session'}`;

  let cur: BotStatus = 'joining';
  // Whether this run ever REPORTED the waiting room. `cur` cannot answer it once an escalation
  // happened: `needs_help` is reachable from `joining` too (a consent gate in front of the lobby).
  let lobbyReported = false;
  const eventTime = (): string => deps.now?.() ?? new Date().toISOString();

  /** The console tail to attach to a FAILED terminal, or `{}` when there is none. Never throws — a
   *  diagnostic must not be able to change how the meeting ended. */
  const failureLogs = (): { bot_logs?: string[] } => {
    try {
      const t = deps.logTail?.();
      return Array.isArray(t) && t.length > 0 ? { bot_logs: t } : {};
    } catch { return {}; }
  };

  const emit = async (status: BotStatus, extra: Partial<LifecycleEvent> = {}): Promise<void> => {
    if (status !== cur && !canTransition(cur, status)) {
      throw new Error(`lifecycle.v1: illegal transition ${cur} → ${status}`);
    }
    cur = status;
    if (status === 'awaiting_admission') lobbyReported = true;
    // A terminal event is the LAST thing anyone hears from this bot — if the meeting was degraded,
    // it says so here or the reason dies with the container. A reporter fault must never change the
    // exit path (P18: report, but never at the cost of the report itself).
    let degraded: Record<string, unknown> | undefined;
    if (isTerminal(status) && deps.degraded) {
      try { degraded = deps.degraded(); } catch { degraded = undefined; }
    }
    let retained: Pick<LifecycleEvent, 'retained_context'> | undefined;
    if (isTerminal(status) && deps.retainedContext) {
      try { retained = deps.retainedContext(); } catch { retained = undefined; }
    }
    await deps.lifecycle.emit(redactEvent({
      ...base,
      status,
      timestamp: extra.timestamp ?? eventTime(),
      ...extra,
      ...(degraded ?? {}),
      ...(status === 'failed' ? failureLogs() : {}),
      ...(retained ?? {}),
    }));
  };

  // The load-bearing FIRST emit (#530). `cur` is already `joining` (the initial state), so this
  // needs no transition guard. When the sink can report reachability we consult it; otherwise the
  // event is emitted normally and treated as reachable (self-host / test sinks have no gate).
  const emitJoining = async (extra: Partial<LifecycleEvent>): Promise<boolean> => {
    const ev: LifecycleEvent = {
      ...base,
      status: 'joining',
      timestamp: extra.timestamp ?? eventTime(),
      ...extra,
    };
    if (deps.lifecycle.emitReachable) return (await deps.lifecycle.emitReachable(redactEvent(ev))) === 'reachable';
    await deps.lifecycle.emit(redactEvent(ev));
    return true;
  };

  // The end signal: a `leave` act, host removal, or a timeout all resolve the active phase.
  let signalEnd: ((r: CompletionReason) => void) | null = null;
  // The reason TEXT a caller of stop() gave (today: a chat stop's `chat_stop:<word>`), carried onto the
  // completed event beside the sealed completion_reason — the liberal reason-text path, no seal bump.
  let endReasonText: string | undefined;
  let ending = false;   // the first signal ends the phase; a page that dies after it is teardown, not a crash
  const ended = new Promise<CompletionReason>((res) => { signalEnd = (r) => { ending = true; res(r); }; });
  // Set by crash(): the page died, and that ended the active phase.
  let crashText: string | undefined;

  // The PRE-ACTIVE abort signal (Bug 2 — the waiting-room-orphan fix): a stop/SIGTERM that arrives
  // while the bot is still `joining`/`awaiting_admission` (blocked inside `deps.join.join()`, waiting
  // in the lobby) must not merely arm the force-exit watchdog and SIGKILL — that leaves the join
  // request live, so Google Meet still shows the bot "asking to join". `stop()` resolves this before
  // `active`; `run()` races the join phase against it and, on abort, WITHDRAWS (cancel the ask-to-join
  // / close the pre-join tab) before emitting terminal.
  let signalAbort: ((r: CompletionReason) => void) | null = null;
  const aborted = new Promise<CompletionReason>((res) => { signalAbort = res; });

  // acts.v1 dispatch. A `leave` command routes through `stop()` — the SAME phase-aware decision the
  // SIGTERM seam uses — so a Stop is honored NO MATTER the phase it arrives in: ACTIVE ⇒ graceful
  // leave; PRE-ACTIVE (still knocking in the lobby) ⇒ abort the join → WITHDRAW the ask-to-join
  // request (#889). Routing `leave` straight to `signalEnd` used to only end the ACTIVE phase, so a
  // lobby `leave` did nothing. reconfigure + voice acts are handled by the live pipeline adapter
  // (no-op for the machine; voice agent is DEFERRED this increment).
  async function handle(act: Act): Promise<void> {
    if (act.action === 'leave') stop('stopped');
  }

  async function run(opts: RunOptions = {}): Promise<MeetingResult> {
    // ── reachability gate (#530, P18) — the FIRST lifecycle emit is LOAD-BEARING ──
    // The `joining` event must be sent regardless; we consult its delivery verdict. Reachable ⇒
    // ZERO added latency (the secondary channel is never probed). Primary unreachable ⇒ probe the
    // secondary (redis); BOTH down ⇒ refuse to join BEFORE any meeting navigation and terminate
    // with the dedicated infra signal — rather than proceeding toward a human meeting the bot can
    // never report about (the 2026-07-09 fresh-node signature: opaque join_failure / stuck-requested).
    const joiningExtra: Partial<LifecycleEvent> = base.container_id ? { container_id: base.container_id } : {};
    const primaryReachable = await emitJoining(joiningExtra);
    if (!primaryReachable) {
      // Either-channel rule: EITHER channel up ⇒ the bot can still report ⇒ proceed. Absent probe
      // ⇒ treated as reachable (never abort on an un-probeable channel).
      const secondaryReachable = deps.reachability ? await deps.reachability.probeSecondary() : true;
      if (!secondaryReachable) {
        // BOTH control-plane channels unreachable → refuse to join. Attempt the terminal on
        // whichever channel answers (likely none — that is fine; on k8s the pod exit code carries
        // it). Use the raw sink (never-throw) and mark `cur` terminal ourselves; the emit here is
        // best-effort and must not mask the exit.
        const unreachable = ['meeting_api_callback', 'redis'];
        cur = 'failed';
        const unreachableDetail =
          `${CONTROL_PLANE_UNREACHABLE}: control plane unreachable at boot (${unreachable.join(', ')}); refused to join`;
        await deps.lifecycle.emit({
          ...base,
          status: 'failed',
          timestamp: eventTime(),
          failure_stage: 'requested',
          completion_reason: 'join_failure',
          infra_fault: CONTROL_PLANE_UNREACHABLE,
          unreachable_channels: unreachable,
          reason: unreachableDetail,
          exit_code: CONTROL_PLANE_UNREACHABLE_EXIT,
          // Ours, unambiguously — the bot never reached the meeting page because OUR control plane
          // was down. `control_plane_unreachable` is a navigation marker, so this classifies
          // `navigation_failure` → `system_fault` and lands in the gate metric where it belongs.
          ...joinEvidenceFor('error', 'requested', { reachedLobby: false }, unreachableDetail),
          ...failureLogs(),
        }).catch(() => { /* the channel that would carry this is the one that is down */ });
        return { exitCode: CONTROL_PLANE_UNREACHABLE_EXIT, status: 'failed', completionReason: 'join_failure' };
      }
    }

    // ── join → admission ──
    // Serialize the driver's intermediate reports so lifecycle.v1 events POST in order even
    // when the driver fire-and-forgets, and SURFACE a contract-illegal transition (log) rather
    // than silently dropping it.
    let reportChain: Promise<void> = Promise.resolve();
    const report: JoinReport = (s, detail) => {
      const extra: Partial<LifecycleEvent> = detail?.reason ? { reason: detail.reason } : {};
      reportChain = reportChain.then(() => emit(s, extra)).catch((e) => {
        console.error(`[bot] lifecycle report '${s}' rejected: ${String(e)}`);
      });
      return reportChain;
    };
    // Subscribe to the command bus BEFORE the join race (#889). A user Stop is delivered as a `leave`
    // command on the bot's channel; when it arrives while the bot is still knocking in the lobby, the
    // orchestrator must ALREADY be listening (redis pub/sub has no backlog) — handle() then routes it
    // through stop() → the pre-active abort race → withdraw. Subscribing only AFTER admission (the old
    // placement) dropped every lobby-phase leave, so a Stop in the waiting room left the bot asking to
    // join. `unsubscribe()` is called on every exit path (pre-active + active) below.
    const unsubscribe = deps.acts.subscribe(handle);
    let outcome: JoinOutcome;
    let joinReason: string | undefined;
    let joinSignals: JoinSignals | undefined;
    try {
      // Race the (possibly long, lobby-blocked) join against a pre-active abort. A stop/SIGTERM in the
      // waiting room resolves `aborted` → we stop waiting, WITHDRAW the join request, and terminate —
      // rather than SIGKILLing a bot that is still asking to join (the waiting-room orphan). The race
      // yields a tagged result so the abort branch narrows cleanly (no symbol-vs-JoinOutcome union).
      const raced = await Promise.race<{ aborted: false; result: JoinResult } | { aborted: true }>([
        deps.join.join(report).then((o) => ({ aborted: false as const, result: normalizeJoin(o) })),
        aborted.then(() => ({ aborted: true as const })),
      ]);
      if (raced.aborted) {
        // WITHDRAW before exit (Bug 2): cancel the ask-to-join / close the pre-join tab so the join
        // request is dropped — bounded + best-effort (the platform withdraw itself caps its clicks;
        // the guaranteed fallback closes the page). The bot never reached active, so the terminal is
        // `failed` (stage = the pre-active stage it was stopped in), attributed to the user stop.
        await Promise.race([
          deps.join.withdraw('stopped').catch(() => { /* best-effort */ }),
          new Promise<void>((resolve) => setTimeout(resolve, 8000)),
        ]);
        const stage = lobbyReported ? 'awaiting_admission' : 'joining';
        const abortDetail = 'stopped while awaiting admission (withdrew the join request)';
        await emit('failed', {
          failure_stage: stage, completion_reason: 'stopped',
          reason: abortDetail, exit_code: 0,
          // `stopped_while_joining` → attribution `user_action`. This row shares its `failed`
          // status with real defects, and counting it as one is precisely how a raw failed-status
          // rate stops meaning anything: the user ended this run themselves.
          ...withAttempt(joinEvidenceFor('stopped', stage, driverSignals(deps.join), abortDetail), deps.nodeName),
        });
        unsubscribe();
        return { exitCode: 0, status: 'failed', completionReason: 'stopped' };
      }
      outcome = raced.result.outcome;
      joinReason = raced.result.reason;
      joinSignals = raced.result.signals;
      await reportChain;   // flush in-flight reports before deciding admission
    } catch (e) {
      unsubscribe();
      // A raw throw out of the join (browser crash, navigation error, an unrecognised platform).
      // The driver parked its measurements before re-raising, so even this path is evidenced —
      // typically as `navigation_failure` (system_fault) off the transport marker in the message.
      const crashDetail = String(e);
      const crashShot = await failureShot(deps);
      await emit('failed', {
        failure_stage: 'joining', completion_reason: 'join_failure', reason: crashDetail, exit_code: 1,
        ...withAttempt(joinEvidenceFor('error', 'joining', driverSignals(deps.join), crashDetail), deps.nodeName, crashShot),
      });
      return { exitCode: 1, status: 'failed', completionReason: 'join_failure' };
    }
    if (outcome !== 'admitted') {
      const reason = OUTCOME_FAIL[outcome];
      unsubscribe();
      // ALWAYS stamp a human `reason` text (#926). A non-admitted verdict carries a completion_reason
      // enum, but the terminal row also needs the human cause or meeting-api synthesizes the
      // uninformative "Bot exited with code 1; reason: None". Prefer the driver's own message
      // (the AdmissionError text — e.g. the Zoom "auth_required" / "host not started" cause); fall
      // back to a derived line so NO reasonless terminal can ever leave this branch.
      const reasonText = joinReason ?? `join ended without admission: ${outcome} → ${reason}`;
      // The stage is DERIVED from where the bot actually got to, not stamped `awaiting_admission`
      // regardless (which it used to be, and which claims a lobby the bot may never have seen). The
      // control plane re-derives it server-side anyway (FM-003), so a truthful payload simply stops
      // the two from disagreeing — and it is the field the taxonomy reads to tell a lobby expiry
      // from a bot that never got there, the exact conflation #1058 measured.
      // `needs_help` alone is not a lobby: a pre-lobby consent gate escalates from `joining`.
      const stage = lobbyReported ? 'awaiting_admission' : 'joining';
      // The screen the join ended on, moved off the pod before it dies (one upload, bounded).
      const shot = await failureShot(deps);
      await emit('failed', {
        failure_stage: stage, completion_reason: reason, reason: reasonText, exit_code: 1,
        ...withAttempt(joinEvidenceFor(outcome, stage, joinSignals, reasonText), deps.nodeName, shot),
      });
      return { exitCode: 1, status: 'failed', completionReason: reason };
    }
    if (cur !== 'active') await emit('active');   // the join driver may already have reported active

    // ── active: arm the time cap first, so it bounds the engine start as well as the session ──
    const cap = opts.maxActiveMs && opts.maxActiveMs > 0
      ? setTimeout(() => signalEnd?.('max_bot_time_exceeded'), opts.maxActiveMs)
      : null;
    try { opts.onActive?.(); } catch { /* a hook must never change the session's course */ }

    // Start the engine, raced against the end signal: a start that never settles still ends at the
    // cap (or on a leave/stop), instead of holding the bot in `active` with nothing armed.
    let started: 'started' | 'ended';
    try {
      started = await Promise.race([
        deps.pipeline.start().then(() => 'started' as const),
        ended.then(() => 'ended' as const),
      ]);
    } catch (e) {
      if (cap) clearTimeout(cap);
      // Already admitted (the browser is seated in the meeting) → LEAVE before exiting, or we
      // strand a ghost participant. Best-effort; never masks the failure.
      deps.recording?.close(recordingKey);
      await deps.join.leave('pipeline_start_failed').catch(() => { /* best-effort */ });
      unsubscribe();
      await emit('failed', { failure_stage: 'active', completion_reason: 'join_failure', reason: String(e), exit_code: 1 });
      return { exitCode: 1, status: 'failed', completionReason: 'join_failure' };
    }
    if (started === 'ended') console.error('[bot] orchestrator: session ended before the engine finished starting');
    // Removal and aloneness are wired once the engine runs (both observe the live session).
    const stopRemoval = started === 'started' ? deps.join.onRemoval(() => signalEnd?.('evicted')) : () => { /* not wired */ };
    const stopAloneness = started === 'started' ? deps.aloneness.onAlone(() => signalEnd?.('left_alone')) : () => { /* not wired */ };

    const reason = await ended;

    // ── graceful teardown (best-effort; never masks the completion reason) ──
    if (cap) clearTimeout(cap);
    unsubscribe();
    stopAloneness();
    stopRemoval();
    // Bound the engine stop: its own transcription budget is shorter, so this only cuts a stop that
    // never settles (a dead capture or connection), which would otherwise hold the bot forever.
    let stopTimer: ReturnType<typeof setTimeout> | undefined;
    await Promise.race([
      deps.pipeline.stop().catch(() => { /* best-effort */ }),
      new Promise<void>((resolve) => { stopTimer = setTimeout(resolve, PIPELINE_STOP_BOUND_MS); }),
    ]);
    if (stopTimer) clearTimeout(stopTimer);
    deps.recording?.close(recordingKey);
    // A crashed page leaves nothing to press Leave on. The bot was in the meeting and what it heard is
    // delivered, so the run completes, as it does when the bot's whole workload dies in a meeting
    // (meeting-api reconcile.py); `reason` says that the page crashed.
    if (crashText !== undefined) {
      await emit('completed', { completion_reason: reason, reason: crashText, exit_code: 1 });
      return { exitCode: 1, status: 'completed', completionReason: reason };
    }
    // Bound the leave: a hung platform leave (e.g. a slow Zoom web-client teardown) must not stall
    // the disposable worker past its SIGKILL grace — that would cut off the recording-master
    // assembly + the `completed` callback flush. Best-effort, raced against an 8s cap.
    await Promise.race([
      deps.join.leave(reason).catch(() => { /* best-effort */ }),
      new Promise<void>((resolve) => setTimeout(resolve, 8000)),
    ]);

    console.error(`[bot] orchestrator: emitting completed (reason=${reason}, from=${cur})`);
    try {
      await emit('completed', { completion_reason: reason, exit_code: 0, ...(endReasonText ? { reason: endReasonText } : {}) });
      console.error('[bot] orchestrator: completed emitted + flushed');
    } catch (e) {
      console.error(`[bot] orchestrator: completed emit THREW: ${String(e)}`);
      throw e;
    }
    return { exitCode: 0, status: 'completed', completionReason: reason };
  }

  /** Trigger a graceful end — wired to SIGTERM/SIGINT at the composition root so the worker is
   *  disposable (P7). If the bot is already `active`, this ends the active phase (leave → flush →
   *  completed). If it is still PRE-ACTIVE (`joining`/`awaiting_admission`, blocked in the lobby),
   *  it instead aborts the join so `run()` WITHDRAWS the waiting-room request rather than being
   *  SIGKILLed into a lobby orphan (Bug 2). After the run ended both are no-ops (resolvers fired). */
  function stop(reason: CompletionReason = 'stopped', reasonText?: string): void {
    if (reasonText && endReasonText === undefined) endReasonText = reasonText;
    if (cur === 'active') {
      signalEnd?.(reason);
    } else {
      // Pre-active: unblock the lobby wait so run() can withdraw + terminate. (Idempotent: a promise
      // resolver only fires once, and once active this branch is never taken.)
      signalAbort?.(reason);
    }
  }

  /** The meeting page died under an active bot. Nothing else reports it: the removal watch reads that page,
   *  and the meeting would stay open until the silence rule or the time cap ended it. Before `active` the
   *  join itself throws. */
  function crash(text: string): void {
    if (cur !== 'active' || ending) return;
    crashText = text;
    signalEnd?.('left_alone');
  }

  return { run, handle, stop, crash };
}
