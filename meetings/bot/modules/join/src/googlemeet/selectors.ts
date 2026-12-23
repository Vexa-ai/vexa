// Centralized Google Meet selectors and indicators
// Keep this file free of runtime logic; export constants only.
//
// TEXT-SELECTOR SEMANTICS (Playwright): quoted `text="foo"` is EXACT match
// (case-sensitive); unquoted `text=foo` is SUBSTRING match (case-insensitive,
// whitespace-normalized). `text*=` is NOT a Playwright engine — such entries
// threw InvalidSelectorError on every locator call and were silently skipped
// by the detectors' try/catch loops (dead selectors). All `text*="foo"`
// entries were replaced with the unquoted substring form on 2026-07-04;
// src/shared/selector-validity.test.ts now gates every selector array.
//
// EXECUTION-CONTEXT SEMANTICS: Playwright engines (`text=`, `:has-text()`)
// exist ONLY on the Playwright side (page.locator). Anything shipped into
// page.evaluate runs through document.querySelector, which understands plain
// CSS and nothing else — a Playwright-only entry there throws SyntaxError on
// every call. Arrays consumed in browser context are declared in
// browserContextSelectorArrays (bottom of this file); the validity gate
// CSS-parses each declared entry, and text-labelled buttons are expressed as
// `{ text: … }` matcher fields, matched in-page against textContent.

export const googleInitialAdmissionIndicators: string[] = [
  // DOM fallback selectors — only indicators that do NOT appear in the lobby.
  // DANGER: Leave call, toolbar, mic/camera toggles all exist in the lobby too!
  // Primary admission signal is active MediaStreams (checked in admission.ts).
  '[data-participant-id]',
  '[data-self-name]',
  'button[aria-label*="Share screen"]',
  'button[aria-label*="Present now"]',
];

export const googleWaitingRoomIndicators: string[] = [
  // Modern waiting room text patterns (2024 Google Meet UI)
  'text="Asking to be let in..."',
  'text=Asking to be let in',
  'text="You\'ll join the call when someone lets you in"',
  'text=You\'ll join the call when someone lets you',
  'text=You’ll join the call when someone lets you', // live Meet copy uses a typographic apostrophe
  'text="Please wait until a meeting host brings you into the call"',
  'text="Waiting for the host to let you in"',
  'text="You\'re in the waiting room"',
  'text="Asking to be let in"',

  // Aria labels and waiting room indicators
  '[aria-label*="waiting room"]',
  '[aria-label*="Asking to be let in"]',
  '[aria-label*="waiting for admission"]',

  // FIX (Vexa-ai/vexa#471, @priitvimberg): the "Asking to be let in" waiting
  // screen shows a "Return to home screen" button. It was listed in
  // googleRejectionIndicators, so the bot false-rejected in ~4s
  // (awaiting_admission_rejected) instead of waiting for the host to admit it.
  // Reclassified as a WAITING indicator; genuine denials are still caught by
  // the "denied your request" text patterns in googleRejectionIndicators.
  'button:has-text("Return to home screen")',
];

// Meet's own end of an unanswered knock (lobby test, 27 Oct 2026): about
// 10 min after "Ask to join", with nobody admitting, Meet swaps the lobby for "No one responded
// to your request to join the call", counts down 60 s, then redirects off meet.google.com
// (workspace.google.com). Nobody said no and nothing broke: the host never answered. The screen
// also shows "Return to home screen" (a waiting indicator, #471), so admission checks this first.
export const googleKnockExpiredIndicators: string[] = [
  'text=No one responded to your request to join',
];

// Meet refused the knock itself (join harness, 29 Oct 2026; also seen in production): right after
// "Ask to join" / "Join now" its CreateMeetingDevice call answers HTTP 403, the page throws
// `DisconnectedError, EndCause = 72, StartupCode = 200`, and the lobby becomes "You can't join this
// video call" with a "Return to home screen" button (a waiting indicator, #471). No meeting device
// exists, so the host has nothing to admit. Admission checks this before the waiting room.
export const googleJoinRefusedIndicators: string[] = [
  "text=You can't join this video call",
  'text=You can’t join this video call', // typographic apostrophe
];

// Meet's JOIN NOTICES: a dialog over the call that offers Leave / Join now and keeps the joiner out of
// the media until it is answered. What a notice says decides who may answer it, and that is read from
// the whole dialog's text (admission.ts readMeetNotice), because one dialog can say several things:
//  - it names Gemini or notes being taken (#1251) or "Your call audio and video will be shared with <notetaker>"
//    (#1727, @manoloalvarez): every participant clicks "Join now" to enter, and so does the bot, also when
//    the same dialog mentions recording or transcription. These are the one exception to #429;
//  - it names recording or transcription and none of those: where the meeting's administrator requires
//    consent, "Join now" is how a participant gives it, so the bot clicks it only when its operator chose
//    to (BotConfig.acceptRecordingNotice).
// The bot never clicks "Leave". Only a dialog that holds a visible "Join now" is a notice: the pre-join
// screen's own button, an in-call "recording" badge and a prompt to START notes are not. The copy is
// English because Meet's page is pinned to English (shared/ui-locale.ts); on a page in another language
// nothing here matches and nothing is clicked.
export const googleNoticeJoinNowSelector = ':is(button, [role="button"]):has-text("Join now")';
export const googleNoticeDialogSelector =
  `:is([role="dialog"], [role="alertdialog"]):has(${googleNoticeJoinNowSelector}:visible)`;
// Word stems, so "recorded", "recording", "transcribed" and "transcript" all count.
export const googleRecordingNoticeText = /record|transcri/i;
const recordingLabel = ':is([aria-label*="record" i], [aria-label*="transcri" i])';
export const googleRecordingNoticeLabelSelector =
  `${googleNoticeDialogSelector}:is(${recordingLabel}, :has(${recordingLabel}))`;
// Answered whatever else the dialog says.
export const googleNotesNoticeText = /taking notes|gemini|will be shared with/i;

// Google's Gemini "take notes for me" in-call consent prompt (Vexa-ai/vexa#454,
// @thatditsyboy; issue #429). This is a consent gate, not mere chrome: until a
// human accepts or declines, the bot is not truly participating, yet the
// surrounding meeting controls can read as "admitted" (status active, 0
// transcriptions). Detected so the bot routes to needs_human_help instead of
// false-reporting ACTIVE.
//
// Targeted at the prompt's distinctive copy ("take notes for me" / "taking
// notes") so it does NOT match the always-present Gemini toolbar button.
//
// NOTE: these selectors are best-effort and SHOULD be confirmed against the
// live prompt DOM (the upstream PR flags its selectors as best-effort) —
// reproduce with a live meeting that has Gemini notes enabled and adjust if
// Google changes the copy.
export const googleConsentPromptIndicators: string[] = [
  // Unquoted text= is substring + case-insensitive, so one entry covers
  // "take notes for me" / "Take notes for me".
  'text=take notes for me',
  '[role="dialog"]:has-text("take notes for me")',
  '[role="alertdialog"]:has-text("take notes for me")',
  'button:has-text("take notes for me")',
  // "taking notes" is dialog-scoped ON PURPOSE: a bare substring would also
  // match the persistent "Gemini is taking notes" in-call pill shown when
  // notes are ALREADY running — that state must not read as a pending consent
  // gate (it would suppress admission for the entire call).
  '[role="dialog"]:has-text("taking notes")',
  '[role="alertdialog"]:has-text("taking notes")',
  // Another notetaker in the call (#1727, @manoloalvarez): Meet shows every joiner "Your call
  // audio and video will be shared with <notetaker>" with Leave / Join now and hands out no media
  // until it is answered. Dialog-scoped, like "taking notes" above.
  '[role="dialog"]:has-text("will be shared with")',
  '[role="alertdialog"]:has-text("will be shared with")',
];

export const googleRejectionIndicators: string[] = [
  // Waiting-room denial patterns. Google Meet can leave some lobby text in
  // the DOM after a host rejects the bot, so these must be checked before
  // waiting-room indicators in admission polling.
  'text=denied your request',
  'text=denied your request to join',
  'text=Your request to join was denied',
  'text=You were denied',
  'text=weren\'t allowed to join',
  'text=weren’t allowed to join', // typographic apostrophe (live Meet copy)
  'text=not allowed to join',
  'text=not admitted',
  'text=can\'t join this call',
  'text=can’t join this call', // typographic apostrophe (live Meet copy)
  'text=cannot join this call',
  'text=Ask to join again',
  'button:has-text("Ask to join again")',

  // Meeting not found or access denied patterns
  'text="Meeting not found"',
  'text="Can\'t join the meeting"',
  'text="Unable to join"',
  'text="Access denied"',
  'text="Meeting has ended"',
  'text="This meeting has ended"',
  'text="Invalid meeting"',
  'text="Meeting link expired"',
  
  // Error dialog indicators (more specific to avoid false positives)
  '[role="dialog"]:has-text("Meeting not found")',
  '[role="alertdialog"]:has-text("Meeting not found")',
  '[role="dialog"]:has-text("meeting not found")',
  '[role="alertdialog"]:has-text("meeting not found")',
  '[role="dialog"]:has-text("Meeting has ended")',
  '[role="alertdialog"]:has-text("Meeting has ended")',
  '[role="dialog"]:has-text("meeting has ended")',
  '[role="alertdialog"]:has-text("meeting has ended")',
  
  // Retry/error buttons
  'button:has-text("Try again")',
  'button:has-text("Retry")',
  'button:has-text("Go back")',
  'button[aria-label*="retry"]',
  'button[aria-label*="try again"]'
];

export const googleAdmissionIndicators: string[] = [
  // Meeting toolbar and controls (most reliable admission indicators)
  'button[aria-label*="Chat"]',
  'button[aria-label*="chat"]',
  'button[aria-label*="People"]',
  'button[aria-label*="people"]',
  'button[aria-label*="Participants"]',
  'button[aria-label*="Leave call"]',
  'button[aria-label*="Leave meeting"]',
  
  // Audio/video controls that appear when in meeting
  'button[aria-label*="Turn off microphone"]',
  'button[aria-label*="Turn on microphone"]',
  'button[aria-label*="Turn off camera"]',
  'button[aria-label*="Turn on camera"]',
  
  // Share and present buttons
  'button[aria-label*="Share screen"]',
  'button[aria-label*="Present now"]',
  
  // Meeting toolbar and controls
  '[role="toolbar"]',
  '[data-participant-id]',
  '[data-self-name]',
  
  // Audio level indicators
  '[data-audio-level]',
  '[aria-label*="microphone"]',
  '[aria-label*="camera"]',
  
  // Meeting controls toolbar
  '[data-tooltip*="microphone"]',
  '[data-tooltip*="camera"]',
  
  // Video tiles and meeting UI
  '[aria-label*="meeting"]',
  'div[data-meeting-id]'
];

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

// Google Meet UI interaction selectors.
//
// ORDER IS AUTHORITATIVE: join.ts resolves these lists top-down on every poll,
// so an earlier entry always beats a later one on the same DOM.
//
// The first entry is the locale-agnostic one; the English literals follow. The
// `text()="Ask to join"` / has-text locators only match an English UI, so a
// Hungarian (or any non-English) Meet lobby cannot be joined by them alone
// (prod ids 13951 13952 14018 14153).
//
// COVERAGE LIMIT — read before adding to this list: the structural entry can
// only see a lobby whose CTA carries NO accessible label. `:not([aria-label])`
// is load-bearing (the lobby's aria-labelled 3-dot menu is otherwise a
// `button[jsname]` with a span, and the humanized click lands on the menu), but
// it also blinds this list to a lobby whose CTA IS aria-labelled. That shape is
// NOT closed by widening this list; the real fix is #856 — the browser's UI
// locale is now pinned (`--lang=en-US`, context `locale`), so Meet renders the
// English lobby by construction and the exact-text entries below are correct,
// not lucky. `findLobbyPrimaryCta` in join.ts still scans, but only as a
// diagnostic (it never clicks) — see its docs.
//
// ORDERING IS AUTHORITATIVE: `waitForAnySelector` resolves this list top-down on
// every poll (ordered, not raced), so list position decides which control wins.
// The EXACT text selectors come FIRST and the broad structural
// `button[jsname]:not([aria-label]):has(span)` entry comes LAST — deliberately
// inverting #917's ordering. With the locale pinned, the exact English match is
// the right control; the broad entry can match a wrong jsname+span button that
// happens to sit earlier in DOM order, so it must only win when nothing exact
// does. Do NOT move the structural entry up, and do NOT delete it (it is the
// last-resort locale-agnostic backstop).
export const googleJoinButtonSelectors: string[] = [
  // Exact text FIRST — correct by construction now the UI locale is pinned (#856).
  '//button[.//span[text()="Ask to join"]]',
  'button:has-text("Ask to join")',
  'button:has-text("Join now")',
  'button:has-text("Join")',
  // Broad structural backstop LAST: a real <button> with Google's jsname token, a
  // text span and no accessible label. Only wins if no exact selector matches.
  'button[jsname]:not([aria-label]):has(span)'
];

// Icon-glyph descendants of a lobby <button>. A button containing any of these
// is an icon affordance (mic / camera / 3-dot menu / "cast this meeting" /
// "use a phone for audio"), never the primary admission CTA — Meet renders that
// one as text only. Consumed by `findLobbyPrimaryCta` in join.ts, which runs in
// BROWSER CONTEXT through document.querySelector, so every entry must be plain
// CSS (declared in browserContextSelectorArrays below; the validity gate
// CSS-parses it). Material icons carry their glyph name as a TEXT node
// ("mic_off", "more_vert"), so excluding these elements is what keeps an
// icon-only button from reading as a text-labelled one.
export const googleLobbyIconGlyphSelectors: string[] = [
  'i',
  'svg',
  'img',
  '[class*="material-icons"]',
  '[class*="material-symbols"]',
  '[data-icon-name]'
];

// A primary CTA label is a couple of words in any language ("Ask to join",
// "Kérvényezés a csatlakozásra", "参加をリクエスト"). Anything longer is prose —
// a disclosure/consent paragraph rendered as a button — and is not a CTA.
export const googleLobbyCtaMaxLabelChars = 48;

export const googleCameraButtonSelectors: string[] = [
  '[aria-label*="Turn off camera"]',
  'button[aria-label*="Turn off camera"]',
  'button[aria-label*="Turn on camera"]'
];

export const googleMicrophoneButtonSelectors: string[] = [
  '[aria-label*="Turn off microphone"]',
  'button[aria-label*="Turn off microphone"]',
  'button[aria-label*="Turn on microphone"]'
];

// Name input — locale-agnostic FIRST. `aria-label="Your name"` is English-only,
// so the non-English lobby (Hungarian: "A neved") never matched and the bot
// could not fill its name. The lobby has exactly one editable text input, so
// match by structure/role; keep the English aria-label + placeholder as
// fallbacks.
// Guest step (seen 12 Nov 2026): some pre-join pages show «Continue as guest» / «Or sign in to join»
// BEFORE the name field. It is the button a person presses to join as a guest; pressing it changes
// nothing about how the bot presents itself. English text: the UI locale is pinned (#856).
export const googleContinueAsGuestSelectors: string[] = [
  'button:has-text("Continue as guest")',
  '[role="button"]:has-text("Continue as guest")'
];

export const googleNameInputSelectors: string[] = [
  // Locale-agnostic: the single text input in the pre-join lobby form.
  'input[jsname][type="text"]',
  'input[type="text"]:not([aria-hidden="true"])',
  'div[jscontroller] input[type="text"]',
  // English fallbacks.
  'input[type="text"][aria-label="Your name"]',
  'input[placeholder*="name"]',
  'input[placeholder*="Name"]'
];

// Authenticated-lobby primary CTA — "Join now" / "Join anyway" / "Switch here" / "Ask to join".
// "Join anyway" is what Meet shows instead of "Join now" when it flags a device problem, which
// in the bot container is always the case (no camera, mic "muted by system"). Without it the
// structural backstop lands on the lobby's Gemini "Start" button (#2048).
// Same ordering rule as googleJoinButtonSelectors above: ordered resolution makes
// list position authoritative, so the EXACT text selectors come FIRST and the
// broad structural `button[jsname]:not([aria-label]):has(span)` entry comes LAST.
// With the UI locale pinned (#856) the English text is correct by construction;
// the broad entry is only the last-resort backstop and must not beat an exact
// match. `findLobbyPrimaryCta` scans here too, diagnostic-only (never clicks).
export const googleAuthJoinCtaSelectors: string[] = [
  // Exact text FIRST.
  'button:has-text("Join now")',
  'button:has-text("Join anyway")',
  'button:has-text("Switch here")',
  'button:has-text("Ask to join")',
  // Broad structural backstop LAST.
  'button[jsname]:not([aria-label]):has(span)'
];

// Signed-out guard probe (authenticated mode): a guest lobby renders a name
// input; a signed-in lobby never does, in any locale. Structural selectors
// FIRST so signed-out detection cannot fail open on a non-English lobby; the
// English aria-label is a fallback only. Kept narrower than
// googleNameInputSelectors on purpose — a false positive here refuses a
// legitimate authenticated join, so the broad bare input[type="text"] catch-all
// is excluded.
export const googleSignedOutLobbyProbeSelectors: string[] = [
  'input[jsname][type="text"]',
  'div[jscontroller] input[type="text"]',
  // English fallback.
  'input[type="text"][aria-label="Your name"]'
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

// Browser-context button matcher — the canonical shape lives in
// ../shared/leave-click (shared with msteams); imported for local use below
// and re-exported so this module's existing importers keep their reference.
import type { BrowserContextButtonMatcher } from "../shared/leave-click";
export type { BrowserContextButtonMatcher };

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

// EXECUTION-CONTEXT DECLARATION — consumed by src/shared/selector-validity.test.ts.
// Arrays named here ship into page.evaluate and run through
// document.querySelector, so the gate additionally CSS-parses them: a
// Playwright parse alone would let `:has-text()` — invalid in that context —
// ship green as a dead selector. Entries may be plain CSS strings or
// BrowserContextButtonMatcher objects (`css` field parsed as CSS; `text`
// fields are raw strings, not selectors).
export const browserContextSelectorArrays: string[] = [
  'googleLeaveButtonMatchers',
  'googleLobbyIconGlyphSelectors',
  'googleMicButtonSelectors',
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
