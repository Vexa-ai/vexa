/**
 * What a failed join says about itself: its completion reason, the stage it reached, and the
 * `join_evidence` block (what failed, whose it is, the timings, the node, the screenshot).
 *
 * Describing a failure must never change how the run ends: every function here returns less rather than throw.
 */
import type { CompletionReason, LifecycleEvent } from '../config/index.js';
import type { JoinDriver, JoinEvidenceBuilder, JoinOutcome, JoinSignals } from './ports.js';

/** The completion reason of each way of not being admitted. */
export const OUTCOME_FAIL: Record<Exclude<JoinOutcome, 'admitted'>, CompletionReason> = {
  rejected: 'awaiting_admission_rejected',
  timeout: 'awaiting_admission_timeout',
  blocked: 'join_failure',
  auth_missing: 'auth_session_missing',
  not_found: 'meeting_not_found',
  invalid: 'validation_error',
  error: 'join_failure',
};

/** The `join_evidence` block, or nothing when `evidence` cannot make one. */
export function joinEvidenceFor(
  evidence: JoinEvidenceBuilder,
  outcome: Exclude<JoinOutcome, 'admitted'> | 'stopped',
  stage: 'requested' | 'joining' | 'awaiting_admission',
  signals: JoinSignals | undefined,
  detail: string | undefined,
): Partial<LifecycleEvent> {
  try {
    const block = evidence(outcome, stage, { ...(signals ?? {}), ...(detail !== undefined ? { detail } : {}) });
    return block ? { join_evidence: block } : {};
  } catch {
    return {};
  }
}

/** Add the node and the stored screenshot key to an evidence block that exists. */
export function withAttempt(
  out: Partial<LifecycleEvent>,
  node: string | undefined,
  screenshotKey?: string,
): Partial<LifecycleEvent> {
  if (!out.join_evidence) return out;
  const evidence = { ...out.join_evidence };
  if (node) evidence.node = node;
  if (screenshotKey) evidence.screenshot_key = screenshotKey;
  return { ...out, join_evidence: evidence };
}

/** The driver's measurements when no join result came back (it threw, or the join was aborted). */
export function driverSignals(join: JoinDriver): JoinSignals | undefined {
  try { return join.lastSignals?.(); } catch { return undefined; }
}

/** The stored key of one screenshot of the screen the join ended on. */
export async function failureShot(take: (() => Promise<string | undefined>) | undefined): Promise<string | undefined> {
  try { return await take?.(); } catch { return undefined; }
}
