/**
 * Transcription: captured audio goes in, transcript.v1 segments come out, and every stretch that could not be
 * transcribed is reported on the meeting's last lifecycle event.
 */
export { createBotPipeline } from './bot-pipeline.js';
export type { AudioLevels, BotPipeline, HintCounters, MissingRange, Transcribe } from './lane.js';
export { createLivePipeline, serr, type LivePipelineDeps, type LiveStage } from './live-pipeline.js';
export { createTranscribe, languageControlFrom } from './stt.js';
export { languageActHandler, observationOf, summarize, type LanguageControl, type LanguageObservation } from './language.js';
export { createSttFaultReporter, type SttFaultReporter, type SttFaultSummary } from './stt-faults.js';
export { EmptyTranscriptWatch } from './empty-transcript.js';
export { describeGaps, mergeDegraded, transcriptGapsReport } from './transcript-gaps.js';
export { audioLevelsReport } from './audio-levels.js';
