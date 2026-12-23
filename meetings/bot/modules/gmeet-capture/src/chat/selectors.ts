/**
 * Everything the chat lookups know about Meet's page, as tables, in the order the lookups try
 * them: stable attributes, then structure (code, in lookups.ts), then icon names, then labels.
 *
 * Meet translates every label into the viewer's language, so labels come last: nothing here may
 * be the only way to find an element in one language.
 */

// ── Layer 1: stable attributes (plain CSS, language-free) ──
/** The chat side-panel toggle: Meet keys each side-panel button by `data-panel-id`; chat is 2. */
export const gmeetChatToggleSelectors: string[] = [
  'button[data-panel-id="2"]',
  '[role="button"][data-panel-id="2"]',
];
export const gmeetChatContainerSelectors: string[] = [
  '[jsname="xySENc"]',
  '[role="list"][aria-live="polite"]',
];
export const gmeetChatMessageSelectors: string[] = [
  '[data-message-id]',
  '[jsname="dTKtvb"]',
];
export const gmeetChatSenderSelectors: string[] = [
  '[data-sender-name]',
  '.poVWob',
  '.YTbUzc',
  '[class*="sender"]',
];
export const gmeetChatTextSelectors: string[] = [
  '[jsname="dTKtvb"]',
  '[data-message-text]',
];

/** Fields that can be the composer — chosen by structure (which panel holds them), never by label. */
export const gmeetChatComposerFieldSelectors: string[] = [
  'textarea',
  '[contenteditable="true"][role="textbox"]',
  '[contenteditable="true"]',
];

// ── Layer 3: icon ligatures (the icon's NAME, identical in every UI language) ──
export const gmeetChatToggleIcons: string[] = ['chat', 'chat_bubble', 'chat_bubble_outline', 'forum'];
export const gmeetChatSendIcons: string[] = ['send'];

// ── Layer 4: multilingual labels (en, nl, de, fr, es, ru, pt, it), case-folded substrings ──
/** Words in the chat toggle's label ("Chat with everyone"). Only matched on a toggle button. */
export const gmeetChatToggleLabels: string[] = [
  'chat',                  // en Chat with everyone · nl Chatten met iedereen · de Mit allen chatten · es Chatear · it Chatta
  'discuter',              // fr Discuter avec tous les participants
  'чат',                   // ru Чат со всеми
  'conversa',              // pt Conversar com todos
];

/** Words in the send button's / composer's label ("Send a message"). */
export const gmeetChatSendLabels: string[] = [
  'send',                                  // en Send a message
  'verzend', 'versturen', 'verstuur', 'stuur', // nl Bericht verzenden / Een bericht sturen
  'senden', 'nachricht',                   // de Nachricht senden
  'envoyer',                               // fr Envoyer un message
  'enviar',                                // es / pt
  'отправ', 'сообщени',                    // ru Отправить сообщение
  'invia',                                 // it Invia un messaggio
];

/** How Meet may label the local participant's own messages, per UI language (whole label). The
 *  recent-sent set and the bot's display name catch the bot's lines when this list misses. */
export const gmeetChatSelfLabels: string[] = [
  'you',                   // en
  'jij', 'u',              // nl
  'sie', 'du', 'ich',      // de (Meet's German UI addresses the viewer as "Sie")
  'vous', 'moi',           // fr
  'tú', 'tu', 'yo',        // es / it
  'вы', 'я',               // ru
  'você', 'eu',            // pt
  'io',                    // it
];
