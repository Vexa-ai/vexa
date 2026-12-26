/**
 * How long one request may take: sized to its audio and its upload, between a floor and a ceiling.
 *
 * A remote service answers a 6 s window in 15 to 28 s at the slow end, and a slow uplink needs time for the
 * body. One fixed timeout would be too short for long windows or too long for short ones.
 */

/** Ceiling (ms). */
export const DEFAULT_STT_REQUEST_TIMEOUT_MS = 90_000;
/** Floor (ms). */
export const DEFAULT_STT_MIN_REQUEST_TIMEOUT_MS = 30_000;
/** Seconds of timeout per second of audio. */
export const DEFAULT_STT_TIMEOUT_PER_AUDIO_SEC = 3;
/** The slowest uplink a request is given time for (bytes/s). */
export const DEFAULT_STT_MIN_UPLOAD_BYTES_PER_SEC = 16 * 1024;

/** min(ceiling, max(floor, perAudioSec × audio seconds + body bytes ÷ slowest uplink)), in ms. */
export function sttRequestTimeoutMs(
  audioSec: number,
  opts: { capMs?: number; minMs?: number; perAudioSec?: number; bodyBytes?: number; minUploadBytesPerSec?: number } = {},
): number {
  const cap = opts.capMs ?? DEFAULT_STT_REQUEST_TIMEOUT_MS;
  const min = opts.minMs ?? DEFAULT_STT_MIN_REQUEST_TIMEOUT_MS;
  const perAudioSec = opts.perAudioSec ?? DEFAULT_STT_TIMEOUT_PER_AUDIO_SEC;
  const uploadMs = ((opts.bodyBytes ?? 0) / (opts.minUploadBytesPerSec ?? DEFAULT_STT_MIN_UPLOAD_BYTES_PER_SEC)) * 1000;
  return Math.round(Math.min(cap, Math.max(min, perAudioSec * audioSec * 1000 + uploadMs)));
}
