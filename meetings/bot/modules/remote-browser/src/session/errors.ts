/**
 * The one typed failure of moving a session: it names the step, so a bot that could not restore
 * its sign-in says so instead of dying on an unexplained command or joining signed-out.
 */

/**
 * A typed, attributed S3-session-sync failure. The restore half THROWS this (an authenticated
 * bot whose session cannot be restored must fail loud with the step named — never die on an
 * unattributed exec, never silently join signed-out); the save half only WARNS (teardown
 * must never hang or fail the exit on a flaky upload — the durable copy simply stays at the
 * last restore).
 */
export class SessionSyncError extends Error {
  constructor(
    public readonly step: 'session-restore' | 'session-save',
    detail: string,
    public readonly cause?: unknown,
  ) {
    super(`[session-store] ${step} failed: ${detail}`);
    this.name = 'SessionSyncError';
  }
}
