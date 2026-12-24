/**
 * The files one session leaves, as one closed table.
 *
 * The part name becomes part of an object key on the server, so the set is closed and must match
 * meeting-api's own list of signal tape parts (SIGNAL_TAPE_PARTS).
 */

/** Every file of a session, by part name. */
export type TapePart = 'captured-signal' | 'stt' | 'captions' | 'csrc' | 'observations' | 'botlog' | 'transcript';

/** The parts the recorder writes as sidecar streams beside the tape. */
export type SidecarPart = 'captions' | 'csrc' | 'observations';

/** File suffix and upload format of each part. Upload order is the order of this table. */
export const TAPE_PARTS: Record<TapePart, { suffix: string; format: 'jsonl' | 'txt' }> = {
  'captured-signal': { suffix: '.captured-signal.jsonl', format: 'jsonl' }, // frames and speaker hints
  stt: { suffix: '.stt.jsonl', format: 'jsonl' },                           // each transcribe request and answer
  captions: { suffix: '.captions.jsonl', format: 'jsonl' },                 // the platform's own captions
  csrc: { suffix: '.csrc.jsonl', format: 'jsonl' },                         // who the transport says was audible
  observations: { suffix: '.observations.jsonl', format: 'jsonl' },         // what the capture path noticed
  botlog: { suffix: '.botlog.txt', format: 'txt' },                         // the bot's own console
  transcript: { suffix: '.transcript.jsonl', format: 'jsonl' },             // the transcript a viewer was left with
};

/** The session's file name stem: the connection id, else the native meeting id, else `session`. */
export function sessionName(inv: { connectionId?: string; nativeMeetingId?: string }): string {
  return inv.connectionId ?? inv.nativeMeetingId ?? 'session';
}

/** The path of one part, given the tape's own path (`<dir>/<session>.captured-signal.jsonl`). */
export function partPath(tapePath: string, part: TapePart): string {
  return tapePath.replace(/\.captured-signal\.jsonl$/, TAPE_PARTS[part].suffix);
}

/** Every file a session may have left. */
export const tapeFiles = (tapePath: string): string[] =>
  (Object.keys(TAPE_PARTS) as TapePart[]).map((part) => partPath(tapePath, part));

/** The transcribe tape beside the frame tape. Kept by name because callers ask for it alone. */
export function sttTapePath(sessionPath: string): string {
  return partPath(sessionPath, 'stt');
}
