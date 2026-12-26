/** The clockwork the two monitors share: how often they look, how often they repeat a fault. */

export const DEFAULT_ALONENESS_POLL_MS = 1_500;

/** How often a persisting capture-fault re-states itself in the log (it is a live incident, not a
 *  one-shot event: a bot that has been deaf for 40 minutes should say so more than once). */
export const CAPTURE_FAULT_LOG_INTERVAL_MS = 60_000;

export interface TimerScheduler {
  setInterval(callback: () => void, ms: number): unknown;
  clearInterval(handle: unknown): void;
}
