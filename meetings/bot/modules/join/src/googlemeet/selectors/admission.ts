/**
 * What tells the bot where its knock stands: admitted, still waiting, refused by Meet, turned down by
 * the host, expired, or held by a notice over the call.
 *
 * Meet leaves old text on the page when the state changes, so the admission wait reads these lists
 * in a fixed order: refused, turned down, expired, admitted, waiting.
 */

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
