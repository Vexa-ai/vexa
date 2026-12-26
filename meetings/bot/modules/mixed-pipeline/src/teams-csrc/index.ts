/**
 * teams-csrc — the Microsoft Teams path: one lane per transport source, the mixed audio routed
 * to the lanes audible at each moment, each lane transcribed like a Google Meet channel.
 */
export { TeamsCsrcGmeetPipeline } from './pipeline.js';
export type { TeamsCsrcGmeetPipelineOptions, TeamsCsrcGmeetPipelineHealth } from './pipeline.js';
export type { TeamsCsrcTranscriptSegment } from './transcript-rows.js';

export { TeamsCsrcChannelizer } from './channelizer.js';
export type { TeamsCsrcChannelizerHealth, TeamsCsrcChannelizerOptions, TeamsCsrcVirtualFrame } from './channelizer.js';

export { ownershipMisfit } from './ownership.js';
export type { CsrcOwnershipInterval, OwnershipMisfit, TurnAudio } from './ownership.js';

export { detectTeamsWordContest, markTeamsWordContests } from './contested-words.js';
export type {
  TeamsContestConfig, TeamsContestRow, TeamsContestSubmission, TeamsRoutedSpan, TeamsWordContest,
} from './contested-words.js';
