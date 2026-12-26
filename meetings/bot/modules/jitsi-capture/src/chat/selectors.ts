/**
 * Where the stock Jitsi chat panel keeps its message list, one message, its sender and its text.
 * Used only when the app's own state is not reachable.
 */

// DOM fallback selectors (stock jitsi chat panel; classic class names).
export const jitsiChatContainerSelectors: string[] = [
  "#chatconversation",
  '[aria-label*="Chat messages"]',
  '[class*="chat-conversation"]',
];
export const jitsiChatMessageSelectors: string[] = [
  ".chatmessage-wrapper",
  ".chatmessage",
  '[class*="chat-message-group"]',
];
export const jitsiChatSenderSelectors: string[] = [
  ".display-name",
  '[class*="display-name"]',
  '[class*="sender"]',
];
export const jitsiChatTextSelectors: string[] = [
  ".usermessage",
  '[class*="usermessage"]',
  '[class*="message-text"]',
];
