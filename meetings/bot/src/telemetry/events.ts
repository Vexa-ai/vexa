/**
 * The structured log line for the tape's own lifecycle.
 *
 * Nothing in a meeting changes when the tape starts, caps or fails to upload, so these lines are
 * the only way to tell a deployment that collects tapes from one that has silently stopped.
 */

/** The events the tape reports. Names ending in `failed` or `invalid` log at `warn`. */
export type SignalEventName =
  | 'tape-started'
  | 'tape-capped'
  | 'tape-uploaded'
  | 'tape-upload-skipped'
  | 'tape-upload-failed'
  | 'cap-invalid'
  | 'part-size-invalid'
  | 'part-roll-failed'
  | 'part-uploaded'
  | 'part-upload-failed'
  | 'part-delete-failed'
  | 'tape-withdrawn'
  | 'tape-withdraw-failed'
  | 'tape-kept'
  | 'tape-keep-failed';

/** Print one JSON line: `{ level, msg, event: "capture_signal.<event>", ...fields }`. */
export function signalEvent(event: SignalEventName, fields: Record<string, unknown> = {}): void {
  console.log(JSON.stringify({
    level: event.endsWith('failed') || event.endsWith('invalid') ? 'warn' : 'info',
    msg: `[capture-signal] ${event}`,
    event: `capture_signal.${event.replace(/-/g, '_')}`,
    ...fields,
  }));
}
