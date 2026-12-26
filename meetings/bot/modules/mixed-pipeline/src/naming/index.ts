/**
 * naming — who is speaking. Binds a human display name to an audio track or a segmentation turn,
 * and publishes a stable "Speaker A/B/C" where no name was proved.
 */
export { TrackNamer } from './track-namer.js';
export type { TrackNaming, TrackNamerOptions, TrackNamerObservation, TrackNamerStats } from './track-namer.js';
export type { TrackEvidence, NameEvidenceKind } from './coincidence.js';
export { speakerLabel } from './speaker-labels.js';
export { normalizeNameForIdentity } from './human-names.js';

export { ClusterNameBinder } from './cluster-name-binder.js';
export type { CommitInfo, ResolvedAttribution, ClusterNameBinderConfig, ResolveOptions } from './cluster-name-binder.js';
export type { HintKind, HintEvent } from './hint-turns.js';

export { correlateSourcesToNames } from './source-name-correlator.js';
export type { Interval, Binding, CorrelationResult, CorrelatorOptions } from './source-name-correlator.js';
