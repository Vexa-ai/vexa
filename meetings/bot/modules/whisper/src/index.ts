/** @vexa/transcribe-whisper — a window of audio in, the model's segments out. Everything a caller may import. */

export { TranscriptionClient } from './transcription-client.js';
export type { TranscribeOptions, TranscriptionClientConfig } from './config.js';
export type { TranscriptionResult, TranscriptionSegment, TranscriptionWord } from './stt-v1.js';
export { TranscriptionError } from './faults.js';
export type { TranscriptionFaultKind } from './faults.js';
export {
  DEFAULT_STT_MIN_REQUEST_TIMEOUT_MS, DEFAULT_STT_REQUEST_TIMEOUT_MS, DEFAULT_STT_TIMEOUT_PER_AUDIO_SEC,
  sttRequestTimeoutMs,
} from './timeout.js';
export { SttGate, bodySaysOverloaded, parseRetryAfter } from './stt-gate.js';
export type { SttGateConfig, SttPressure } from './stt-gate.js';
export {
  STRICT_MIN_AUDIO_SEC, STRICT_MIN_AVG_LOGPROB, confidenceFilterFromEnv, isLowConfidenceSegment,
  isSureOfQuietVoice, quietVoiceSegments,
} from './confidence.js';
export type { ConfidenceFilterMode } from './confidence.js';
export { voicedSeconds } from './voice.js';
export {
  LEVEL_STEPS, LevelCount, VOICE_TEXT_OVER_SILENCE, VOICE_UNDER_SEND_LEVEL, VOICE_WITHOUT_TEXT, VOICE_WITHOUT_TEXT_SEC,
  isMusicMarker, levelAt, levelStep,
} from './heard.js';
export type { HeardLevels } from './heard.js';
export {
  SsrfError, allowanceAdmitsHost, allowanceAdmitsIp, guardedLookup, isBlockedHostname, isBlockedIp,
  isNeverAllowedIp, literalAddress, parseAllowance, resolveHost, validateUrl,
} from './url-guard.js';
export type { OperatorAllowance, Resolver } from './url-guard.js';
export { setLogger } from './log.js';
