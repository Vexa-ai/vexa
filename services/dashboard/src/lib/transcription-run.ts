/** The latest transcription of a meeting's recording, as meeting-api records it in `meeting.data`. */
export interface TranscriptionRun {
  id: string;
  state: "running" | "done" | "failed";
  started_at: string;
  expires_at?: string;
  segments?: number;
  reason?: string;
  /** The result is the previous transcript, put back. */
  restored?: boolean;
  /** The transcript this one replaced, kept and able to be put back. */
  previous?: { id: string; segments: number };
}

const FAILURES: Record<string, string> = {
  empty_result: "No speech was found in the recording.",
  no_recording: "The recording is missing or cannot be read.",
  not_kept: "The present text could not be kept safe, so it was not replaced.",
  changed: "The transcript was written to meanwhile.",
  interrupted: "The server stopped before it finished.",
  unavailable: "The transcription service was busy or took too long.",
};

/** The run to show. One still `running` past its `expires_at` was cut off by a restart. */
export function transcriptionRun(data: unknown, now: number = Date.now()): TranscriptionRun | null {
  const run = (data as { transcription_run?: TranscriptionRun } | null | undefined)?.transcription_run;
  if (!run?.id) return null;
  if (run.state === "running" && run.expires_at && Date.parse(run.expires_at) <= now) {
    return { ...run, state: "failed", reason: "interrupted" };
  }
  return run;
}

export function transcriptionFailure(run: TranscriptionRun): string {
  return FAILURES[run.reason ?? ""] ?? "The transcription service could not process the recording.";
}

/** Whether `name` is on in `VEXA_FEATURES`: a comma list, `all`, and `-name` to take one back. */
export function featureOn(name: string, raw: string | undefined): boolean {
  let on = false;
  for (const part of (raw ?? "").toLowerCase().split(",")) {
    const token = part.trim();
    const bare = token.replace(/^[-+]+/, "").trim();
    if (bare === "all" || bare === name) on = !token.startsWith("-");
  }
  return on;
}
