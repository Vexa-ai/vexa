/**
 * The door of the Teams chat: open the panel, say whether the meeting chat can be read, read other people's lines,
 * and prepare a line for the host to type.
 */
export { createTeamsChat } from './reader.js';
export type { TeamsChat, TeamsChatMessage, TeamsChatOptions } from './reader.js';
export { openTeamsChatPanel } from './panel.js';
export type { TeamsChatBarrier } from './panel.js';
export {
  prepareTeamsChatSend, awaitTeamsChatLanded, TEAMS_CHAT_COMPOSER_MARK, TEAMS_CHAT_SEND_MARK,
} from './send.js';
export type { TeamsChatSendPrepared } from './send.js';
