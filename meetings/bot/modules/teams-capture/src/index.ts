/**
 * @vexa/teams-capture — MS Teams' contribution to the mixed lane.
 *
 * Like Zoom, Teams delivers one mixed audio stream (captured by
 * @vexa/mixed-capture-core); this module provides the WHO signal:
 *   - createTeamsSpeakers: watches Teams' voice-level "blue-square" outline to
 *     detect the active speaker → a mixed-capture.v1 `hint` (kind 'dom-outline').
 *   - createTeamsChat: reads the chat panel (content tier).
 *   - createTeamsCaptions: reads Teams' live closed captions when they are ON —
 *     an ALTERNATIVE speaker-attribution SOURCE (Teams attributes each caption to
 *     a named participant itself). Best-effort and DIAGNOSTIC in this iteration:
 *     it feeds neither the transcript nor the mixed-pipeline name binder.
 */
export { createTeamsSpeakers } from './speakers/watcher.js';
export {
  extractTeamsSpeakerName,
  isSelfParticipantSurface,
  teamsNameFromStream,
  plausibleNameFromLeaves,
} from './speakers/tile-name.js';
export { isTeamsDisplayNameCandidate } from './speakers/name-guard.js';
export {
  teamsParticipantSelectors,
  teamsNameSelectors,
  teamsParticipantIdSelectors,
  teamsMeetingContainerSelectors,
} from './speakers/selectors.js';
export type { TeamsSpeakers, TeamsSpeakersOptions } from './speakers/watcher.js';
export type { TeamsSpeakerIdentity } from './speakers/participants.js';
export type { TeamsNameCandidateContext } from './speakers/name-guard.js';
export type {
  TeamsSpeakerHealth,
  TeamsNameUnresolvedObservation,
  TeamsSignalAbsentObservation,
  TeamsIndicatorFiredObservation,
  TeamsIndicatorSilentObservation,
  TeamsProducerObservation,
  TeamsRosterScan,
} from './speakers/observations.js';
export type { TeamsSpeakingIndicator } from './speakers/indicators.js';
export {
  TEAMS_PRODUCER_DOM_TRACE_SCHEMA,
  TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS,
  TEAMS_PRODUCER_DOM_TRACE_MAX_TILES,
  teamsProducerDomTraceNameTokens,
  TeamsProducerDomTraceAdmissionError,
} from './producer-dom-trace/schema.js';
export { parseTeamsProducerDomTrace, serializeTeamsProducerDomTrace } from './producer-dom-trace/codec.js';
export type {
  TeamsProducerDomTrace,
  TeamsProducerDomTraceAdmissionCode,
  TeamsProducerDomTraceHeader,
  TeamsProducerDomTraceTileState,
  TeamsProducerDomTraceNameToken,
} from './producer-dom-trace/schema.js';
export { createTeamsChat } from './chat.js';
export type { TeamsChat, TeamsChatMessage } from './chat.js';
export { createTeamsCaptions } from './captions/reader.js';
export { teamsCaptionSelectors } from './captions/selectors.js';
export type { TeamsCaptions, TeamsCaptionsOptions } from './captions/reader.js';
export type {
  TeamsCaptionEvent,
  TeamsCaptionsHealth,
  TeamsCaptionsActiveObservation,
  TeamsCaptionsLostObservation,
  TeamsCaptionsAbsentObservation,
  TeamsCaptionSpeakerUnresolvedObservation,
  TeamsCaptionObservation,
} from './captions/observations.js';
