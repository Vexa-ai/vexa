/**
 * @vexa/gmeet-pipeline — the GMEET lane (channel-routed).
 *
 *   gmeet-capture.v1 (named per-channel audio) ─► channel router
 *        ├─ per-channel sliding-window buffer + LocalAgreement confirm (shared engine)
 *        └─ shared/whisper transcription.v1 transcribe (injected)
 *   ─► transcript.v1 (named segments)
 *
 * Overlap-safe: each participant channel transcribes independently and the speaker
 * name is bound at capture (glow↔channel), so there is NO downstream namer and no
 * diarization. Contrast @vexa/mixed-pipeline (one mixed stream, names from hints).
 */
export { createGmeetPipeline, formatCoverage } from './pipeline/gmeet-pipeline.js';
export type { GmeetPipeline, GmeetPipelineOptions, TranscriptionProgress } from './pipeline/gmeet-pipeline.js';
export { SpeakerStreamManager, VOICE_TEXT_OVER_SILENCE, VOICE_WITHOUT_TEXT } from './speaker-streams/manager.js';
export { isMusicMarker } from '@vexa/transcribe-whisper';
export type { SpeakerStreamManagerConfig, CoverageStats, LaneLevels, ProgressStats, SttPressureView, MissingRange } from './speaker-streams/manager.js';
export { isHallucination } from './hallucinations/filter.js';
export { setLogger } from './log.js';
export type { TranscriptSegment, TranscriptSink, TimestampedWord, TranscriptMeta, Source } from './contracts/transcript-v1.js';
