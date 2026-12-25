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
export { teamsNameFromStream, plausibleNameFromLeaves } from './speakers/tile-name.js';
export {
  teamsParticipantSelectors,
  teamsNameSelectors,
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
