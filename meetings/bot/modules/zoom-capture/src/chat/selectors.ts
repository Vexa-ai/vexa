/**
 * Where Zoom keeps its chat in the page: the message list, one message, its sender and its text.
 * Zoom has used several class names over time; each list is tried most specific first.
 */

// Candidate selectors, most-specific first. Zoom has used several over time.
export const zoomChatContainerSelectors = [
  '[aria-label="Chat Message List"]',
  '.chat-virtuoso-wrapper',
  '#chat-list-content',
  '.chat-list-content',
  '.chat-container__chat-list',
  '[class*="chat-list"]',
  '[class*="chat-message-list"]',
];
export const zoomChatMessageSelectors = [
  '[id^="chat-message-"]',
  '.new-chat-message__container',
  '[class*="chat-message-item"]',
  '[class*="chatMessage"]',
  'div[data-index]',
];
export const zoomChatSenderSelectors = [
  '.chat-message-text__user-name',
  '[class*="user-name"]',
  '[class*="userName"]',
  '[class*="sender"]',
  '[class*="display-name"]',
];
export const zoomChatTextSelectors = [
  '[class*="chat-message-text"]',
  '[class*="message-text"]',
  '[class*="messageText"]',
  '.text-wrapper',
  '[class*="text-content"]',
];
