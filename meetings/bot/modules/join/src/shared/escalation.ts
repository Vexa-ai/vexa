/**
 * When a join looks stuck, ask for a person: decide that the moment has come, open the live view,
 * tell the embedder once, and grant the lobby wait extra time for someone to step in.
 *
 * Called from every platform's admission loop. The trigger fires once per process.
 */
import { log, callNeedsHumanHelpCallback } from "../_host";
import { startVncStack } from "./debug-view";

let escalationTriggered = false;

export interface EscalationResult {
  reason: string;
  urgency: 'high' | 'critical';
}

/**
 * Check if escalation should be triggered based on admission state.
 * Called from each platform's admission poll loop.
 * Returns non-null if escalation is needed.
 */
export function checkEscalation(
  elapsedMs: number,
  timeoutMs: number,
  unknownStateDurationMs: number,
  joinFailed?: boolean,
  pageAlive?: boolean
): EscalationResult | null {
  if (escalationTriggered) return null;

  if (elapsedMs > timeoutMs * 0.8) {
    return { reason: 'waiting_room_timeout_approaching', urgency: 'high' };
  }
  if (unknownStateDurationMs > 10_000) {
    return { reason: 'unknown_blocking_state', urgency: 'critical' };
  }
  if (joinFailed && pageAlive) {
    return { reason: 'join_error_page_alive', urgency: 'critical' };
  }
  return null;
}

/**
 * Trigger escalation: start VNC stack and notify meeting-api.
 * Idempotent — only fires once until `settleEscalationAtLobby` ends the request.
 */
export async function triggerEscalation(botConfig: any, reason: string): Promise<void> {
  if (escalationTriggered) return;
  escalationTriggered = true;

  log(`[Escalation] Triggered: ${reason}`);
  await startVncStack();
  await callNeedsHumanHelpCallback(botConfig, reason);
}

/**
 * The waiting room was just reported, which replaces `needs_human_help` as the bot's state. If what the
 * bot asked help for still stands (`standing`, its reason), ask again, or the request is lost under the
 * waiting room. Otherwise the request is over, and a later blocker may ask anew.
 */
export async function settleEscalationAtLobby(botConfig: any, standing?: string): Promise<void> {
  if (!escalationTriggered) return;
  if (standing) await callNeedsHumanHelpCallback(botConfig, standing);
  else escalationTriggered = false;
}

/**
 * Extra time (ms) granted when escalation is active, so the user has time to intervene.
 */
export function getEscalationExtensionMs(): number {
  return escalationTriggered ? 5 * 60 * 1000 : 0;
}

export function wasEscalationTriggered(): boolean {
  return escalationTriggered;
}

export function resetEscalation(): void {
  escalationTriggered = false;
}
