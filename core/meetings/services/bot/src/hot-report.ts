/**
 * When audio first flowed, for the hot report (bot-hot.v1 Report): meeting-api's automatic stop counts a launch
 * whose capture bundle joined but heard nothing for minutes as a failure.
 *
 * - `audio_ms`: from joining (the first `active`) to the first remote frame with energy; 0 when audio flowed
 *   before the join was reported.
 * - `no_audio_ms`: while none has flowed, how long the bot has been in the meeting without it.
 * Neither before the join. Reported on every lifecycle event after it, the terminal one included.
 *
 * `watchFirstAudio` sends the report once more the moment audio first flows after the join (a repeated `active`
 * lifecycle event), so meeting-api can tell a launch that joined and hears nothing while it still runs. A bot that does
 * this says so with `audio_signal: true` on its report.
 */
export interface AudioReport { audio_ms?: number; no_audio_ms?: number }

export function audioReport(joinedAt: number | undefined, firstAudioAt: number | undefined, now: number): AudioReport {
  if (joinedAt === undefined) return {};
  if (firstAudioAt !== undefined) return { audio_ms: Math.max(0, Math.round(firstAudioAt - joinedAt)) };
  return { no_audio_ms: Math.max(0, Math.round(now - joinedAt)) };
}

export interface FirstAudioWatch {
  /** the bot reported `active` */
  joined: () => boolean;
  /** when audio first flowed, once it has */
  firstAudioAt: () => number | undefined;
  /** sends the report once; best-effort, never awaited */
  send: () => void;
  everyMs?: number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

export const FIRST_AUDIO_POLL_MS = 2_000;

/** Calls `send` once, at the first look that finds the bot joined and audio flowing. Returns the stop: after it, or
 *  after `send`, nothing more is sent. Its timer does not keep the process alive. */
export function watchFirstAudio(w: FirstAudioWatch): () => void {
  const setTimer = w.setTimer ?? ((fn: () => void, ms: number) => {
    const h = setInterval(fn, ms);
    (h as { unref?: () => void }).unref?.();
    return h;
  });
  const clearTimer = w.clearTimer ?? ((h: unknown) => clearInterval(h as ReturnType<typeof setInterval>));
  let done = false;
  let handle: unknown;
  const stop = () => {
    if (done) return;
    done = true;
    clearTimer(handle);
  };
  handle = setTimer(() => {
    if (done || !w.joined() || w.firstAudioAt() === undefined) return;
    stop();
    try { w.send(); } catch { /* a report: never a fault of the bot */ }
  }, w.everyMs ?? FIRST_AUDIO_POLL_MS);
  return stop;
}
