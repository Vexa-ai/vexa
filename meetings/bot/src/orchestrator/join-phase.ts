/**
 * The join phase: ask to join, wait to be admitted, and end in `failed` with a reason and evidence if the bot
 * is not let in, the join breaks, or it is stopped while still waiting.
 */
import type { CompletionReason } from '../config/index.js';
import type { JoinOutcome, JoinResult } from './ports.js';
import type { LifecycleReporter } from './lifecycle-reporter.js';
import type { MeetingResult, OrchestratorDeps } from './run.js';
import { bounded } from './bounded.js';
import { OUTCOME_FAIL, driverSignals, failureShot, joinEvidenceFor, withAttempt } from './join-failure.js';

type JoinDeps = Pick<OrchestratorDeps, 'join' | 'evidence' | 'nodeName' | 'failureScreenshot'>;

/** How long a withdrawal of the request to join may take before the bot gives up on it. */
export const WITHDRAW_BOUND_MS = 8000;

/**
 * Run the join. Resolves undefined when the bot is admitted (and `active` is reported), or the failed result
 * after the terminal `failed` report.
 *
 * | How the join ended | completion_reason | exit |
 * |---|---|---|
 * | stopped while waiting | `stopped` (the request to join is withdrawn first) | 0 |
 * | the driver threw | `join_failure` | 1 |
 * | not admitted | per `OUTCOME_FAIL` | 1 |
 */
export async function joinAndAwaitAdmission(
  reporter: LifecycleReporter,
  deps: JoinDeps,
  aborted: Promise<CompletionReason>,
  /** Why the bot was stopped, when whoever stopped it said so. */
  stopText: () => string | undefined = () => undefined,
): Promise<MeetingResult | undefined> {
  let raced: { aborted: true } | { aborted: false; result: JoinResult };
  try {
    raced = await Promise.race([
      deps.join.join(reporter.report).then((o) => ({ aborted: false as const, result: normalizeJoin(o) })),
      aborted.then(() => ({ aborted: true as const })),
    ]);
  } catch (e) {
    return failThrownJoin(reporter, deps, String(e));
  }

  if (raced.aborted) return withdrawAndFail(reporter, deps, stopText());

  await reporter.flushed();
  const { outcome } = raced.result;
  if (outcome !== 'admitted') return failRefusedJoin(reporter, deps, outcome, raced.result);

  if (reporter.current() !== 'active') await reporter.emit('active');   // the driver may have reported it
  return undefined;
}

/** A driver may answer with a bare outcome or with one that carries its reason and measurements. */
function normalizeJoin(r: JoinOutcome | JoinResult): JoinResult {
  return typeof r === 'string' ? { outcome: r } : r;
}

/** The stage a failed join is reported at: where the bot got to, not where it was heading. */
function stageReached(reporter: LifecycleReporter): 'joining' | 'awaiting_admission' {
  return reporter.lobbyReported() ? 'awaiting_admission' : 'joining';
}

/** Withdraw the pending request to join (bounded), then report `failed` as a stop, with the reason it was given. A bot killed
 *  while it still asks stays on the host's screen as someone waiting. */
async function withdrawAndFail(reporter: LifecycleReporter, deps: JoinDeps, stopText?: string): Promise<MeetingResult> {
  await bounded(deps.join.withdraw('stopped'), WITHDRAW_BOUND_MS);
  const stage = stageReached(reporter);
  const detail = stopText ?? 'stopped while awaiting admission (withdrew the join request)';
  await reporter.emit('failed', {
    failure_stage: stage, completion_reason: 'stopped', reason: detail, exit_code: 0,
    ...withAttempt(joinEvidenceFor(deps.evidence, 'stopped', stage, driverSignals(deps.join), detail), deps.nodeName),
  });
  return { exitCode: 0, status: 'failed', completionReason: 'stopped' };
}

/** The driver threw (a browser crash, a navigation error): the measurements it kept still make the evidence. */
async function failThrownJoin(reporter: LifecycleReporter, deps: JoinDeps, detail: string): Promise<MeetingResult> {
  const shot = await failureShot(deps.failureScreenshot);
  await reporter.emit('failed', {
    failure_stage: 'joining', completion_reason: 'join_failure', reason: detail, exit_code: 1,
    ...withAttempt(joinEvidenceFor(deps.evidence, 'error', 'joining', driverSignals(deps.join), detail), deps.nodeName, shot),
  });
  return { exitCode: 1, status: 'failed', completionReason: 'join_failure' };
}

/** Not admitted. The report always carries a reason in words: the driver's own when it gave one. */
async function failRefusedJoin(
  reporter: LifecycleReporter,
  deps: JoinDeps,
  outcome: Exclude<JoinOutcome, 'admitted'>,
  result: JoinResult,
): Promise<MeetingResult> {
  const completionReason = OUTCOME_FAIL[outcome];
  const reason = result.reason ?? `join ended without admission: ${outcome} → ${completionReason}`;
  const stage = stageReached(reporter);
  const shot = await failureShot(deps.failureScreenshot);
  await reporter.emit('failed', {
    failure_stage: stage, completion_reason: completionReason, reason, exit_code: 1,
    ...withAttempt(joinEvidenceFor(deps.evidence, outcome, stage, result.signals, reason), deps.nodeName, shot),
  });
  return { exitCode: 1, status: 'failed', completionReason };
}
