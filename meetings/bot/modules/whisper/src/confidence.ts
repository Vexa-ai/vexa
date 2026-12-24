/**
 * The rule for a segment Whisper itself was unsure of. Such a segment is dropped before it
 * reaches any caller.
 *
 * Two modes. 'off' is the rule that is always on. 'strict' also drops a segment decoded with an
 * average log-probability under STRICT_MIN_AVG_LOGPROB; it was measured on 10 s windows, where it
 * removed every invented segment in English and Russian for under 1% of real words lost. On short
 * windows real speech scores lower too, so strict applies only from STRICT_MIN_AUDIO_SEC up.
 */
export type ConfidenceFilterMode = 'off' | 'strict';

/** Strict applies only to requests with at least this much audio (s). Env: VEXA_STRICT_MIN_AUDIO_SEC. */
export const STRICT_MIN_AUDIO_SEC = Number((typeof process !== 'undefined' && process.env?.VEXA_STRICT_MIN_AUDIO_SEC) || 8);

/** Strict: below this average log-probability a segment is not trusted. Env: VEXA_STRICT_MIN_AVG_LOGPROB. */
export const STRICT_MIN_AVG_LOGPROB = Number((typeof process !== 'undefined' && process.env?.VEXA_STRICT_MIN_AVG_LOGPROB) || -1.0);

/** The lowest average log-probability at which text over a voice quieter than the level gates is
 *  kept. The strict threshold can raise it, never lower it. */
const QUIET_VOICE_MIN_AVG_LOGPROB = STRICT_MIN_AVG_LOGPROB > -1 ? STRICT_MIN_AVG_LOGPROB : -1;

/** Whether the service gave this text a score, and one that is good enough for a quiet voice. */
export function isSureOfQuietVoice(score: unknown): boolean {
  return typeof score === 'number' && Number.isFinite(score) && score >= QUIET_VOICE_MIN_AVG_LOGPROB;
}

/** The segments of an answer to a request sent only for a quiet voice that may become text: those with
 *  a start and an end, in that order, beginning inside the `audioSec` seconds sent, holding words and
 *  scored by `isSureOfQuietVoice`, each ending no later than the audio sent. */
export function quietVoiceSegments<S extends { start?: unknown; end?: unknown; text?: unknown; avg_logprob?: unknown }>(
  segments: readonly S[], audioSec: number): (S & { start: number; end: number; text: string })[] {
  return segments.filter((s): s is S & { start: number; end: number; text: string } =>
    Number.isFinite(s.start) && Number.isFinite(s.end)
    && (s.start as number) >= 0 && (s.end as number) > (s.start as number) && (s.start as number) < audioSec
    && typeof s.text === 'string' && s.text.trim() !== '' && isSureOfQuietVoice(s.avg_logprob))
    .map((s) => ({ ...s, end: Math.min(s.end, audioSec) }));
}

/**
 * A segment is dropped when any row holds:
 *
 *   always   no_speech_prob > 0.6  and  avg_logprob < -1.0
 *   always   compression_ratio > 2.4          (a loop)
 *   always   avg_logprob < -1.3
 *   strict   avg_logprob < STRICT_MIN_AVG_LOGPROB
 */
export function isLowConfidenceSegment(
  s: { avg_logprob?: number; no_speech_prob?: number; compression_ratio?: number },
  mode: ConfidenceFilterMode = 'off',
): boolean {
  if (s.no_speech_prob !== undefined && s.avg_logprob !== undefined && s.no_speech_prob > 0.6 && s.avg_logprob < -1.0) return true;
  if (s.compression_ratio !== undefined && s.compression_ratio > 2.4) return true;
  if (s.avg_logprob !== undefined && s.avg_logprob < -1.3) return true;
  if (mode === 'strict' && s.avg_logprob !== undefined && s.avg_logprob < STRICT_MIN_AVG_LOGPROB) return true;
  return false;
}

/** The mode from BOT_STT_CONFIDENCE_FILTER: only "strict" turns strict on. */
export function confidenceFilterFromEnv(value: string | undefined): ConfidenceFilterMode {
  return (value ?? '').trim().toLowerCase() === 'strict' ? 'strict' : 'off';
}
