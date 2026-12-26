/**
 * Before joining, make sure the bot can report: if neither control-plane channel answers, it refuses to join
 * a meeting it could never report about.
 *
 * The first `joining` report is the probe, so a reachable control plane costs no extra time. Only when it
 * cannot be delivered is the second channel asked. Either one up is enough to go on.
 */
import type { ControlPlaneProbe, JoinEvidenceBuilder } from './ports.js';
import type { LifecycleReporter } from './lifecycle-reporter.js';
import type { MeetingResult } from './run.js';
import { joinEvidenceFor } from './join-failure.js';

/** The exit code of a refused join. A bot is a bare pod that is never restarted, so its exit code is what an
 *  operator reads; this one is distinct from a failed join (1). */
export const CONTROL_PLANE_UNREACHABLE_EXIT = 3;

/** The `infra_fault` value and the opening word of `reason` on that terminal event. It is not a lifecycle.v1
 *  completion reason: the event carries `join_failure` with `failure_stage: requested`. */
export const CONTROL_PLANE_UNREACHABLE = 'control_plane_unreachable';

/** The channels named in `unreachable_channels`. */
export const CONTROL_PLANE_CHANNELS = ['meeting_api_callback', 'redis'] as const;

/**
 * Report `joining`. Resolves undefined when the bot may go on, or the refused result after a best-effort
 * `failed` report that names both channels.
 */
export async function passReachabilityGate(
  reporter: LifecycleReporter,
  probe: ControlPlaneProbe | undefined,
  evidence: JoinEvidenceBuilder,
): Promise<MeetingResult | undefined> {
  if (await reporter.emitJoining()) return undefined;
  if (!probe || (await probe.probeSecondary())) return undefined;

  const detail =
    `${CONTROL_PLANE_UNREACHABLE}: control plane unreachable at boot (${CONTROL_PLANE_CHANNELS.join(', ')}); refused to join`;
  await reporter.emitFailedBestEffort({
    failure_stage: 'requested',
    completion_reason: 'join_failure',
    infra_fault: CONTROL_PLANE_UNREACHABLE,
    unreachable_channels: [...CONTROL_PLANE_CHANNELS],
    reason: detail,
    exit_code: CONTROL_PLANE_UNREACHABLE_EXIT,
    ...joinEvidenceFor(evidence, 'error', 'requested', { reachedLobby: false }, detail),
  });
  return { exitCode: CONTROL_PLANE_UNREACHABLE_EXIT, status: 'failed', completionReason: 'join_failure' };
}
