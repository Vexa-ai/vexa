/**
 * The door of the Meet chat: read other participants' lines, and write a line that counts only
 * once it shows in the message list.
 */
export { createGmeetChat } from './reader.js';
export type { GmeetChat, GmeetChatMessage, GmeetChatOptions } from './reader.js';
export {
  sendGmeetChatMessage, prepareGmeetChatSend, awaitGmeetChatLanded, countGmeetChatLines,
  GMEET_CHAT_COMPOSER_MARK, GMEET_CHAT_SEND_MARK,
} from './send.js';
export type { GmeetChatSendFailure, GmeetChatSendResult } from './send.js';
export { rememberGmeetChatSent } from './own-lines.js';
export {
  findGmeetChatContainer, findGmeetChatComposer, findGmeetChatSendButton, findGmeetChatToggle,
  gmeetChatPanelState, openGmeetChatPanel,
} from './lookups.js';
export type { GmeetChatHit } from './lookups.js';
export { isShown, isRecaptcha } from './visible.js';
