/**
 * Where Zoom keeps its chat in the page: the button that opens the panel, the message list, one message, its sender
 * and its text, the field a line is written in, and whom it goes to. Zoom has used several class names over time; each list is tried most specific first.
 */

/** The footer's chat button. Its label says what a click does: "open the chat panel" or "close the chat panel".
 *  Zoom hides the footer when the pointer rests, so only its presence counts, not whether it is visible. */
export const zoomChatToggleSelector = 'button[aria-label*="chat panel"]';

export const zoomChatContainerSelectors = [
  '[aria-label="Chat Message List"]',
  '.chat-virtuoso-wrapper',
  '#chat-list-content',
  '.chat-list-content',
  '.chat-container__chat-list',
  '[class*="chat-list"]',
  '[class*="chat-message-list"]',
];
/** One message, by the class only a chat message has: looked for in the whole page. */
export const zoomChatMessageSelector = '.new-chat-message__container';
/** One message, by names other parts of the page may use too: looked for in the message list only. */
export const zoomChatLooseMessageSelectors = [
  '[id^="chat-message-"]',
  '[class*="chat-message-item"]',
  '[class*="chatMessage"]',
  'div[data-index]',
];
export const zoomChatSenderSelectors = [
  '.chat-item__sender',
  '.chat-message-text__user-name',
  '[class*="user-name"]',
  '[class*="userName"]',
  '[class*="sender"]',
  '[class*="display-name"]',
];
export const zoomChatTextSelectors = [
  '.chat-rtf-box__display',
  '.new-chat-message__text-box',
  '.new-chat-message__content',
  '[class*="chat-message-text"]',
  '[class*="message-text"]',
  '[class*="messageText"]',
  '.text-wrapper',
  '[class*="text-content"]',
];
/** The mark of a line written from this seat. */
export const zoomChatOwnLineSelector = '[class*="text-box--self"]';

/** The field a line is written in: rich text now, a plain text field in older pages. */
export const zoomChatComposerSelectors = [
  '.chat-rtf-box__editor-outer [contenteditable="true"]',
  '.chat-rtf-box__editor[contenteditable="true"]',
  '.tiptap[contenteditable="true"]',
  '.ProseMirror[contenteditable="true"]',
  '.chat-box__chat-textarea',
];
/** Any field a person could write in: looked for around the message list only. */
export const zoomChatAnyFieldSelector = '[contenteditable="true"],textarea';

export const zoomChatSendSelectors = ['.chat-rtf-box__send', '[class*="chat-rtf-box__send"]'];
/** Zoom marks a send button that does nothing by its class. */
export const zoomChatSendDisabledSelector = '[class*="send--disabled"]';

/** The control that names whom a line goes to, and opens the choice when there is one. */
export const zoomChatReceiverSelectors = [
  '#chatReceiverMenu',
  '.chat-receiver-list__receiver',
  '.chat-receiver-list__read-only-receiver',
];
export const zoomChatReceiverNameSelectors = ['.chat-receiver-list__label', '.chat-receiver-list__receiverName'];
/** Shown beside a name when the line would go to that person alone. */
export const zoomChatPrivateSelector = '[class*="privately"]';
export const zoomChatReceiverChoiceSelectors = ['.chat-receiver-list__menu-item', '[role="menuitemradio"]'];

/** Any button of the meeting's footer: with one there and no chat button, the meeting has no chat. */
export const zoomFooterButtonSelector = '.footer-button-base__button,[class*="footer-button"]';
