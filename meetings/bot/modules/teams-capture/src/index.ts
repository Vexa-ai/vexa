/**
 * The front door of @vexa/teams-capture. Teams gives one mixed audio stream (from
 * @vexa/mixed-capture-core); this module says who speaks and what is written.
 *   - createTeamsSpeakers: a hint when a participant's voice-level outline starts or stops.
 *   - createTeamsChat: each new chat message once; prepareTeamsChatSend and awaitTeamsChatLanded let the
 *     host write a line into the chat.
 *   - createTeamsCaptions: Teams' live captions, for diagnostics only; they feed neither the
 *     transcript nor the naming.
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
export {
  createTeamsChat,
  openTeamsChatPanel,
  prepareTeamsChatSend,
  awaitTeamsChatLanded,
  TEAMS_CHAT_COMPOSER_MARK,
  TEAMS_CHAT_SEND_MARK,
} from './chat/index.js';
export type {
  TeamsChat,
  TeamsChatMessage,
  TeamsChatOptions,
  TeamsChatBarrier,
  TeamsChatSendPrepared,
} from './chat/index.js';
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
