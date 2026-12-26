/**
 * The service's JSON as a result, with the segments the model invented removed here, once, so no caller has to.
 *
 * Two checks. Low confidence: the model's own scores say the segment is junk. Silence: the audio under the
 * segment is near-silent, so its text ("Thank you.") was made up.
 */

import { isLowConfidenceSegment, isSureOfQuietVoice, quietVoiceSegments, STRICT_MIN_AUDIO_SEC, type ConfidenceFilterMode } from './confidence.js';
import { log } from './log.js';
import type { TranscriptionResult, TranscriptionSegment } from './stt-v1.js';
import { voicedSeconds } from './voice.js';

/**
 * `silentSegmentRms`: text over audio quieter than this is treated as invented.
 * `quietVoiceRms`: the quietest step that can count as a voice there (`keepQuietVoice`). It lies under the first; a
 * value set above it would keep no quiet voice at all, so then both take their defaults.
 */
export function silenceLevels(env: Record<string, string | undefined>): { silentSegmentRms: number; quietVoiceRms: number } {
  const silentSegmentRms = Number(env.VEXA_SILENT_SEGMENT_RMS || 0.004);
  const quietVoiceRms = Number(env.VEXA_QUIET_VOICE_RMS || 0.0025);
  if (!env.VEXA_QUIET_VOICE_RMS || quietVoiceRms <= silentSegmentRms) return { silentSegmentRms, quietVoiceRms };
  log(`[STT] VEXA_QUIET_VOICE_RMS=${quietVoiceRms} is above VEXA_SILENT_SEGMENT_RMS=${silentSegmentRms}: using the built-in values of both`);
  return silenceLevels({});
}
const { silentSegmentRms: SILENT_SEGMENT_RMS, quietVoiceRms: QUIET_VOICE_RMS } = silenceLevels((typeof process !== 'undefined' && process.env) || {});

/** Read the answer to a request of `audioSec` seconds, drop low-confidence segments and rebuild the text. */
export function readAnswer(
  data: any,
  { audioSec, language, confidenceFilter, quietVoiceOnly }:
  { audioSec: number; language?: string; confidenceFilter: ConfidenceFilterMode; quietVoiceOnly: boolean },
): TranscriptionResult {
  const answered: any[] = data.segments || [];
  // Judged as the service sent them: below, a missing start or end reads as 0.
  const counted: any[] = quietVoiceOnly ? quietVoiceSegments(answered, audioSec) : answered;
  if (counted.length < answered.length) log(`[STT] quiet voice: left out ${answered.length - counted.length}/${answered.length} segment(s) without usable times, words or a good score`);
  const segments: TranscriptionSegment[] = counted.map((s) => ({
    start: s.start || 0,
    end: s.end || 0,
    text: s.text || '',
    avg_logprob: s.avg_logprob,
    no_speech_prob: s.no_speech_prob,
    compression_ratio: s.compression_ratio,
    words: s.words,
  }));
  // Strict was measured on long windows: in a short one real speech scores lower too.
  const filter = audioSec >= STRICT_MIN_AUDIO_SEC ? confidenceFilter : 'off';
  const kept = segments.filter((s) => !isLowConfidenceSegment(s, filter));
  if (kept.length < segments.length) logDropped(segments.filter((s) => !kept.includes(s)), segments.length, filter);
  // An answer without segments cannot be scored and keeps its text, but not for a quiet voice.
  const unscored = quietVoiceOnly ? '' : data.text || '';
  return {
    text: segments.length ? textOf(kept) : unscored,
    language: data.language || language || 'unknown',
    language_probability: data.language_probability ?? 0,
    duration: data.duration || 0,
    segments: kept,
  };
}

/** Drop the segments placed over near-silent audio, and rebuild the text. */
export function dropSilentSegments(result: TranscriptionResult, audio: Float32Array, sampleRate: number, keepQuietVoice: boolean): TranscriptionResult {
  const kept = result.segments.filter((segment) => {
    const from = Math.max(0, Math.floor(segment.start * sampleRate));
    const to = Math.min(audio.length, Math.ceil(segment.end * sampleRate));
    if (to <= from) return true;   // no usable span to listen to
    const heard = audio.subarray(from, to);
    if (rms(heard) >= SILENT_SEGMENT_RMS) return true;
    if (!keepQuietVoice || !isSureOfQuietVoice(segment.avg_logprob)) return false;
    return voicedSeconds(heard, sampleRate, QUIET_VOICE_RMS) >= Math.min(0.25, heard.length / sampleRate / 3);
  });
  const all = result.segments.length;
  if (kept.length === all) return result;
  log(`[STT] dropped ${all - kept.length}/${all} segment(s) placed over silence`);
  const overSilence = result.segments.filter((s) => !kept.includes(s)).map((s) => ({ start: s.start, end: s.end }));
  return { ...result, segments: kept, text: textOf(kept), overSilence };
}

function logDropped(dropped: TranscriptionSegment[], of: number, filter: ConfidenceFilterMode): void {
  log(`[STT] dropped ${dropped.length}/${of} low-confidence segment(s)`);
  if (filter !== 'strict') return;
  log(`[STT-CONFIDENCE] strict: dropped ${dropped.map((s) =>
    `${(+s.start).toFixed(1)}-${(+s.end).toFixed(1)}s avg_logprob=${s.avg_logprob?.toFixed?.(2)} no_speech=${s.no_speech_prob?.toFixed?.(2)}`).join('; ')}`);
}

const textOf = (segments: TranscriptionSegment[]): string => segments.map((s) => s.text.trim()).filter(Boolean).join(' ');

function rms(samples: Float32Array): number {
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}
