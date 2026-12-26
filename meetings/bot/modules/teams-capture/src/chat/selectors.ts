/**
 * Where Teams keeps its chat in the page. Each list is tried in order, the most trusted first. `data-tid` values and
 * id prefixes are names in Teams' code and do not change with the page's language; a label does, and stands last.
 */

/** The meeting toolbar's chat button. */
export const teamsChatButtonSelectors = ['#chat-button', '[data-tid="chat-button"]', 'button[data-inp="chat-button"]'];
/** Its label on an English page, for a toolbar that names it no other way. Never "Chat with <somebody>". */
export const teamsChatButtonLabel = /^(chat|(show|hide|open|close) (chat|conversation))\b(?! with)/i;

export const teamsChatListSelectors = [
  '#chat-pane-list',
  '[data-tid="chat-pane-list"]',
  '[data-tid="message-pane-list-viewport"]',
  '[data-tid="message-pane-list-runway"]',
  '[data-tid="chat-message-list"]',
  '[data-tid="chatPaneMessageList"]',
];
/** A live region other parts of the page use too: the chat only when it holds a message. */
export const teamsChatLooseListSelector = '[role="log"]';
/** Shown while the list still fetches lines. */
export const teamsChatLoaderSelector = '[data-testid="virtual-list-loader"]';

export const teamsChatMessageSelectors = [
  '[data-tid="chat-pane-message"]',
  '[id^="message-body-"]',
  '[data-mid]',
  '[data-tid="message"]',
];
/** What the list holds beside messages: "the meeting started", who came and went, the day. */
export const teamsChatNoticeSelector = '[data-tid="control-message-renderer"],.fui-Divider__wrapper,.fui-Divider';

export const teamsChatSenderSelectors = [
  '[data-tid="message-author-name"]',
  '[id^="author-"]',
  '[class*="ChatMessage__author"]',
  '[class*="ChatMyMessage__author"]',
  '[class*="author-name"]',
  '[class*="authorName"]',
];
export const teamsChatTextSelectors = [
  '[id^="content-"]',
  '[data-tid="messageBodyContent"]',
  '[data-tid="message-body"]',
  '[data-tid="message-content"]',
];
/** The line a reply answers, repeated inside the reply: somebody else's words, under an id of their own. */
export const teamsChatQuoteSelector = [
  '[data-tid="quoted-reply-card"]',
  '[data-tid="referencePreview"]',
  '[data-track-module-name="messageQuotedReply"]',
  '[itemtype*="schema.skype.com/Reply"]',
].join(',');
/** Parts of a message that are neither its sender nor its text. */
export const teamsChatAsideSelector = [
  'time', 'button', '[id^="timestamp-"]', '[id^="edited-"]', '[data-tid="message-status"]', '[data-tid="message-avatar"]',
  '[data-tid="diverse-reaction-pill-button"]',
].join(',');

/** Fluent's chat components: one for the reader's own message, another for everybody else's. */
export const teamsChatOwnSelector = '[class*="fui-ChatMyMessage"]';
export const teamsChatOthersSelector = '[class*="fui-ChatMessage"]';
/** A line Teams could not send. */
export const teamsChatFailedSelector = '[data-tid*="message-failed"],[data-tid*="send-failed"],[data-tid*="failed-to-send"]';

export const teamsChatComposerSelectors = [
  '[data-tid="ckeditor"]',
  '[role="textbox"][contenteditable="true"]',
  '[contenteditable="true"]',
  'textarea',
];
/** The fields that are a chat composer wherever they stand. */
export const teamsChatNamedComposerSelectors = [
  '[data-tid="ckeditor"]', '[aria-label="Type a message"]', '[placeholder="Type a message"]',
];
export const teamsChatSendSelectors = [
  '[data-tid="newMessageCommands-send"]',
  '[data-tid="sendMessageCommands-send"]',
  'button[name="send"]',
];

/** A pane of another chat, by a word of its `data-tid`: a breakout room's, the lobby's, a channel thread's. */
export const teamsOtherChatName = /breakout|lobby|channel-replies/i;
/** Attributes that may carry the id of the chat a pane shows. */
export const teamsChatThreadAttributes = ['id', 'data-tid', 'data-thread-id', 'data-conversation-id', 'data-convid', 'data-chat-id'];
/** A Teams chat's id. One between two people ends in `unq.gbl.spaces`. */
export const teamsChatThreadId = /19:[^\s"'/]+@(thread\.(v2|tacv2|skype)|unq\.gbl\.spaces)/i;
