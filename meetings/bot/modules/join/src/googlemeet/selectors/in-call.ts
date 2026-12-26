/**
 * What the bot looks for once it is in the call: participants and who is speaking, the signs that it
 * was removed, its microphone, and the way out.
 */
import type { BrowserContextButtonMatcher } from "../../shared/leave-click";

// Participant-related selectors for speaker detection
export const googleParticipantSelectors: string[] = [
  'div[data-participant-id]', // Primary Google Meet participant selector
  '[data-participant-id]',
  '[aria-label*="participant"]',
  '[data-self-name]',
  '.participant-tile',
  '.video-tile'
];

export const googleSpeakingClassNames: string[] = [
  'Oaajhc', // Google Meet speaking animation class
  'HX2H7',  // Alternative speaking class
  'wEsLMd', // Another speaking indicator
  'OgVli',  // Additional speaking class
  'speaking', 
  'active-speaker', 
  'speaker-active', 
  'speaking-indicator',
  'audio-active', 
  'mic-active', 
  'microphone-active', 
  'voice-active',
  'speaking-border', 
  'speaking-glow', 
  'speaking-highlight'
];

export const googleSilenceClassNames: string[] = [
  'gjg47c', // Google Meet silence class
  'silent', 
  'muted', 
  'mic-off', 
  'microphone-off', 
  'audio-inactive',
  'participant-silent', 
  'user-silent', 
  'no-audio'
];

export const googleParticipantContainerSelectors: string[] = [
  '[data-participant-id]',
  '[data-self-name]',
  '.participant-tile',
  '.video-tile',
  '[jsname="BOHaEe"]' // Google Meet meeting container
];

// Google Meet name selectors for participant identification
export const googleNameSelectors: string[] = [
  // Google Meet specific name selectors
  'span.notranslate', // Primary name element in Google Meet
  '[data-self-name]',
  '.zWGUib',
  '.cS7aqe.N2K3jd',
  '.XWGOtd',
  '[data-tooltip*="name"]',
  '[aria-label*="name"]',
  '.participant-name',
  '.display-name',
  '.user-name'
];

// Google Meet speaking indicators (primary speaker detection)
export const googleSpeakingIndicators: string[] = [
  // Semantic attribute — survives CSS class rotation across GMeet releases
  '[data-audio-level]:not([data-audio-level="0"])',
  // Obfuscated class names — may rotate with GMeet UI updates
  '.Oaajhc', // Speaking animation class
  '.HX2H7',  // Alternative speaking class
  '.wEsLMd', // Another speaking indicator
  '.OgVli'   // Additional speaking class
];

// Where Meet shows what people write: the message list and each message. removal.ts reads no notice in there.
export const googleChatSelectors: string[] = [
  '[jsname="xySENc"]',
  '[role="list"][aria-live="polite"]',
  '[data-message-id]',
  '[jsname="dTKtvb"]',
];

// The full-page screens Meet shows once the bot is out: removed by the host, or the meeting ended.
// Whole-text matches, and removal.ts reads them only when the call controls are gone, because a
// participant can type any of these sentences into the chat.
export const googleCallOverScreenTexts: string[] = [
  "You were removed from the meeting",
  "You've been removed from the meeting",
  "You’ve been removed from the meeting",
  "You have been removed from the meeting",
  "Removed from meeting",
  "You can't rejoin this meeting",
  "You can’t rejoin this meeting",
  "This meeting has ended",
  "The meeting has ended",
  "Meeting is over",
  "The host has ended the meeting",
];
export const googleCallControlsSelector = 'button[aria-label*="Leave call"]';

// Google Meet removal/error state indicators.
// NOTE (mirroring #600 on Teams): no generic role/class catch-alls (`[role="alert"]`,
// `[role="alertdialog"]`, `.error-message`, `.connection-error`, `.meeting-error`) or
// transient `Reconnecting` copy here. Routine Google Meet toasts and reconnect banners
// match those selectors mid-call and would trip a false removal -> self-leave ->
// `completed(evicted)`. Keep this list strictly to explicit terminal text signals.
export const googleRemovalIndicators: string[] = [
  // Explicit removal / eviction messages
  'text="You\'ve been removed from the meeting"',
  'text="You’ve been removed from the meeting"',
  'text="You were removed from the meeting"',
  'text="Someone removed you from the meeting"',
  'text="Removed from the meeting"',

  // Meeting / call ended messages
  'text="Meeting ended"',
  'text="The call ended"',
  'text="Call ended"',
  'text="This call has ended"',
  'text="Your call has ended"',
  'text="You left the meeting"',
  'text="You returned to the home screen"',

  // Permanent connection loss (never transient Reconnecting or generic alerts)
  'text="Connection lost"',
  'text="Unable to connect"'
];

// Google Meet meeting container selectors
export const googleMeetingContainerSelectors: string[] = [
  '[jsname="BOHaEe"]', // Primary Google Meet container
  '[role="main"]',
  'body'
];

// Google Meet participant ID selectors
export const googleParticipantIdSelectors: string[] = [
  '[data-participant-id]',
  '[data-self-name]',
  '[jsinstance]'
];

// Google Meet comprehensive leave matchers (stateless - covers all scenarios).
// BROWSER CONTEXT: consumed inside page.evaluate via document.querySelector —
// declared in browserContextSelectorArrays below, so the validity gate
// CSS-parses every `css` field. Tried in order; first visible match wins.
export const googleLeaveButtonMatchers: BrowserContextButtonMatcher[] = [
  // Primary Google Meet leave button
  { css: 'button[aria-label="Leave call"]' },

  // Alternative leave patterns
  { css: 'button[aria-label*="Leave"]' },
  { css: 'button[aria-label*="leave"]' },
  { css: '[role="toolbar"] button[aria-label*="Leave"]' },

  // End meeting alternatives
  { css: 'button[aria-label*="End meeting"]' },
  { text: 'End meeting' },
  { text: 'End call' },
  { css: 'button[aria-label*="Hang up"]' },
  { text: 'Hang up' },

  // Confirmation dialog buttons (secondary)
  { text: 'Leave meeting' },
  { text: 'Just leave the meeting' },
  { text: 'Leave' },

  // Dialog-specific patterns
  { css: '[role="dialog"] button', text: 'Leave' },
  { css: '[role="dialog"] button', text: 'End meeting' },
  { css: '[role="alertdialog"] button', text: 'Leave' },

  // Generic close/cancel patterns
  { text: 'Close' },
  { css: 'button[aria-label="Close"]' },
  { text: 'Cancel' },
  { css: 'button[aria-label="Cancel"]' },

  // Fallback patterns
  { css: 'input[type="button"][value="Leave"]' },
  { css: 'input[type="submit"][value="Leave"]' }
];

// Google Meet people/participant panel selectors
export const googlePeopleButtonSelectors: string[] = [
  'button[aria-label^="People"]',
  'button[aria-label*="people"]',
  'button[aria-label*="Participants"]',
  'button[aria-label*="participants"]',
  'button[aria-label*="Show people"]',
  'button[aria-label*="show people"]',
  'button[aria-label*="View people"]',
  'button[aria-label*="view people"]',
  'button[aria-label*="Meeting participants"]',
  'button[aria-label*="meeting participants"]',
  'button:has(span:contains("People"))',
  'button:has(span:contains("people"))',
  'button:has(span:contains("Participants"))',
  'button:has(span:contains("participants"))',
  'button[data-mdc-dialog-action]',
  'button[data-tooltip*="people"]',
  'button[data-tooltip*="People"]',
  'button[data-tooltip*="participants"]',
  'button[data-tooltip*="Participants"]'
];

// ---- In-meeting microphone control (#1866: a voice bot reads it before it clicks it) ----
// Meet labels the toggle by the action it performs: "Turn off microphone (ctrl + d)" while the mic is
// on, "Turn on microphone (ctrl + d)" while it is off. Other controls also mention the microphone
// (device settings); the bot uses the first whose label states on or off. Read in page.evaluate.
export const googleMicButtonSelectors: string[] = [
  'button[aria-label*="microphone" i]',
  '[role="button"][aria-label*="microphone" i]',
  'button[data-tooltip*="microphone" i]',
];
