/**
 * The one typed failure of moving a session: it names the step, so a bot that could not restore
 * its sign-in says so instead of dying on an unexplained command or joining signed-out. Restore
 * throws it; a failed save is only logged (s3-store.ts), so teardown never hangs on a flaky upload.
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
