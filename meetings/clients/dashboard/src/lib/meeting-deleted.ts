// The meetings API's answer for a meeting whose owner deleted its transcript and recording: the
// transcript read answers 410 with `detail.error` "transcript_deleted", and the meeting stays in
// the list. Only that answer counts: an unknown meeting (404), a refused one and a broken server
// keep their own pages.

/** Whether a failed request's status and parsed body are the deleted-meeting answer. */
export function isMeetingDeleted(failure: unknown): boolean {
  const { status, details } = (failure ?? {}) as { status?: unknown; details?: unknown };
  if (status !== 410) return false;
  const detail = (details as { detail?: unknown } | null | undefined)?.detail;
  return typeof detail === "object" && detail !== null
    && (detail as { error?: unknown }).error === "transcript_deleted";
}
