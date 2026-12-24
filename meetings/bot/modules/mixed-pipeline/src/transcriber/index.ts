/**
 * transcriber — the mixed lane itself: one mixed stream in, named transcript segments out, for platforms
 * whose turns are cut by a turn source (Zoom, Jitsi, a captured browser tab).
 */
export { ChunkedTranscriber } from './chunked-transcriber.js';
export { PROVISIONAL_SPEAKER } from './settings.js';
export { SILENCE_RMS } from './missed-edge.js';
export type {
  ChunkedTranscriberCallbacks, ChunkSegment, LaneClock, LaneStats, MissingRange, TurnSourceObservation,
} from './callbacks.js';
export { hallucinationRule, teamsWindowHallucinationRule } from './hallucination-gate.js';
export type { HallucinationRule, SuppressedSegment } from './hallucination-gate.js';
