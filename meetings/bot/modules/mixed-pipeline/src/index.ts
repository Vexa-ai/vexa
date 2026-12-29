/**
 * @vexa/mixed-pipeline — named transcript segments out of one mixed audio stream.
 *
 *   Microsoft Teams     teams-csrc/   a lane per transport source, named by track
 *   Zoom, Jitsi, a tab  transcriber/  turns cut by a turn source, named by track or by hint
 *
 * Every name a host uses is exported here. This door loads the segmentation model's runtime, which takes memory and
 * time at the start. Two folders therefore have a door of their own for a host that needs no model: `./naming` for names
 * and `./teams-csrc` for the Teams lane. Code that runs at the start of every bot uses those two for values; a type may
 * come from here. Nothing outside the module imports any other path.
 */
export { ChunkedTranscriber, hallucinationRule } from './transcriber/index.js';
export type {
  ChunkedTranscriberCallbacks, ChunkSegment, LaneClock, MissingRange, TurnSourceObservation,
  HallucinationRule, SuppressedSegment,
} from './transcriber/index.js';
export { PyannoteTurnSource, PyannoteSegmenter, CsrcTurnSource, CSRC_HYSTERESIS_MS, CSRC_DEATH_MS } from './turns/index.js';
export type {
  BoundaryEvent, BoundarySource, PyannoteSegmenterConfig,
  TurnSource, TurnSourceCallbacks, TurnSourceHealth, TransportEvent, TurnCloseReason,
  TurnOpenedEvent, TurnGrownEvent, TurnClosedEvent,
} from './turns/index.js';
export { ClusterNameBinder, TrackNamer, correlateSourcesToNames, normalizeNameForIdentity, speakerLabel } from './naming/index.js';
export type {
  Interval, Binding, CorrelationResult, CorrelatorOptions,
  TrackNaming, TrackEvidence, TrackNamerOptions,
  HintKind, HintEvent,
} from './naming/index.js';
export {
  TeamsCsrcChannelizer, TeamsCsrcGmeetPipeline, detectTeamsWordContest, markTeamsWordContests, ownershipMisfit,
} from './teams-csrc/index.js';
export type {
  TeamsCsrcChannelizerHealth, TeamsCsrcChannelizerOptions, TeamsCsrcVirtualFrame,
  TeamsContestConfig, TeamsContestRow, TeamsContestSubmission, TeamsRoutedSpan, TeamsWordContest,
  CsrcOwnershipInterval, OwnershipMisfit, TeamsCsrcGmeetPipelineHealth, TeamsCsrcGmeetPipelineOptions, TeamsCsrcTranscriptSegment,
} from './teams-csrc/index.js';
export { VirtualClock } from './replay/index.js';
export type { VirtualClockOptions } from './replay/index.js';
