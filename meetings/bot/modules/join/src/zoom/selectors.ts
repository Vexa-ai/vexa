// Zoom Web Client (browser-based) selectors — verified from live DOM inspection
// Navigate to: https://app.zoom.us/wc/MEETING_ID/join?pwd=PASSWORD
//
// NOTE vs the monolith: chat-panel and speaker-tile selectors are RECORDING/observe
// concerns and stay in vexa-bot. This brick keeps what join / admission / leave /
// removal read, and the bot's own microphone button.

// ---- Pre-join page ----

// Name input — two web-client variants:
//   React client  (app.zoom.us/wc/<id>/join):  <input id="input-for-name">
//   Classic client(app.zoom.us/wc/join/<id>):  <input id="inputname" placeholder="Your Name">
// Zoom redirects guest joins to the classic client for some meetings, so match both.
export const zoomNameInputSelector = '#input-for-name, #inputname, input[placeholder="Your Name" i]';

// Join button — React: <button class="zm-btn preview-join-button ..."> (disabled until name);
//               Classic: <button id="joinBtn" class="btn btn-primary ... submit">Join</button>
export const zoomJoinButtonSelector = 'button.preview-join-button, #joinBtn';

// Passcode field of the pre-join, for a meeting whose link did not carry the passcode.
export const zoomPasscodeInputSelector = '#input-for-pwd, input[placeholder*="passcode" i], input[placeholder*="password" i], input[type="password"]';

// Zoom's captcha box (in the form from the start, hidden until Zoom asks) and Google's challenge window.
export const zoomCaptchaSelector = '.CaptchaContainer, #recaptcha, iframe[src*="recaptcha"][src*="bframe"]';

// Any of these on the page means the bot is still on the pre-join page, whatever else matches.
export const zoomPreJoinMarkers = [
  zoomNameInputSelector,
  zoomJoinButtonSelector,
  'input[placeholder*="passcode" i], input[placeholder*="password" i]',
];
// Lower-case copy of the pre-join and passcode screens, for when their controls are not found.
export const zoomPreJoinTexts = ['enter meeting info', 'meeting passcode'];

// Mute button in preview: <button id="preview-audio-control-button" aria-label="Mute">
export const zoomPreviewMuteSelector = '#preview-audio-control-button';

// Stop Video button in preview: <button id="preview-video-control-button" aria-label="Stop Video">
export const zoomPreviewVideoSelector = '#preview-video-control-button';

// Permission dialog (React portal): shown twice — once for camera+mic, once for mic only
// Button text: "Continue without microphone and camera"
// (its other button is "Allow", which the bot presses: join.ts)
export const zoomPermissionDismissSelector = 'button:has-text("Continue without microphone and camera")';

// The buttons of the cookie-consent banner, in the order the bot tries them. The banner is a [role="alertdialog"].
export const zoomCookieBannerSelectors = ['#onetrust-accept-btn-handler', '#onetrust-reject-all-handler'];

// ---- In-meeting admission indicators ----

// Leave button: most reliable signal that bot is inside the meeting
// <button aria-label="Leave" class="footer-button-base__button ax-outline footer-button__button">
export const zoomLeaveButtonSelector = 'button[aria-label="Leave"]';

// The footer's own microphone button, for a bot that speaks. Its aria-label names what a click does: "mute my
// microphone" while it is on, "unmute my microphone" while it is off, "Join Audio" while the call has no audio.
// The participants panel has "Mute" buttons for other people, so no selector matches the bare word.
export const zoomMicButtonSelectors = [
  'button.join-audio-container__btn',
  'button[aria-label*="mute my microphone" i]',
];

// The meeting app container
export const zoomMeetingAppSelector = '.meeting-app';

// ---- In-meeting "More" menu: incoming video ----
// The footer's More button opens a grid of `.more-button__item-box` buttons. One of them toggles
// between aria-label "Stop Incoming Video" and "Start Incoming Video" (live DOM, 2026-10-22). The
// More button's own aria-label carries a trailing space ("More meeting control "), hence the prefix
// match. All three run in the page through document.querySelector, so they are plain CSS.
export const zoomMoreMeetingControlSelector = 'button[aria-label^="More meeting control"]';
export const zoomStopIncomingVideoSelector = '[aria-label="Stop Incoming Video"]';
export const zoomStartIncomingVideoSelector = '[aria-label="Start Incoming Video"]';

// Footer controls matched on DOM PRESENCE: Zoom hides the toolbar a few seconds after the pointer
// stops, so their visibility says nothing about being in the meeting. Redundant on purpose, since
// Zoom changes and A/B tests this DOM; any one match is enough.
export const zoomInMeetingMarkers = [
  'button[aria-label="Leave"]',
  'button[aria-label*="Leave"]',
  '.footer__leave-btn',
  'button.join-audio-container__btn',
  'button.send-video-container__btn',
  'button[aria-label*="participants list"]',
  'button[aria-label*="chat panel"]',
  '#wc-footer',
  '.footer-button-base__button',
];

// ---- Zoom's error page ----
// title="Error - Zoom", text such as "This meeting link is invalid (3,001)". Zoom serves it for a link that
// leads to no meeting and also for a meeting whose host has not started it, so the page does not say which.
export const zoomInvalidMeetingTitle = 'Error - Zoom';

// ---- Self-refreshing hold page (instead of the pre-join) ----
// Served at the /wc/<id>/join?wpk=… URL while the meeting cannot be entered yet, on Zoom's marketing
// chrome (OneTrust banner) with title "<topic> - Zoom". Live DOM, 2026-10-21, while the host account
// was in a different meeting:
//   <div id="prompt" align="center">
//     <h4>The host has another meeting in progress</h4>
//     <p class="sign-link">If you are the host, please <a href="/signin">sign in</a> to start meeting</p>
//     <p class="msg-reload">The page will refresh in 5 seconds, or <a id="refresh">reload the page</a> now.</p>
//   </div>
// The page reloads itself every ~5 s and becomes the pre-join once the host's other meeting ends.
// Matched by structure (the reload control inside #prompt), so a localised headline still matches.
export const zoomSelfRefreshingHoldSelector = '#prompt #refresh, #prompt .msg-reload';
export const zoomHoldHeadlineSelector = '#prompt h4, #prompt h3, #prompt h2';

// ---- Sign-in required (host admits authenticated users only) ----
// Case-insensitive substrings of the page text; the name field never renders on this page.
export const zoomSignInToJoinText = 'sign in to join';
export const zoomAuthRequiredTexts = [
  zoomSignInToJoinText,
  'authentication is required',
  'only authenticated users can join',
  'this meeting requires authentication',
];

// ---- App-only page (instead of the pre-join) ----
// Zoom serves it to a browser for a meeting only its own app may enter; end-to-end encryption is the
// known cause. It offers the app and its download, and no way to join from the browser. Case-insensitive
// substrings of the page text: every one of the first list is there, and none of the second.
export const zoomAppOnlyTexts = ['join from zoom workplace app', 'download now'];
export const zoomBrowserJoinTexts = ['join from your browser', 'join from browser', 'join from this browser'];

// ---- Waiting room indicators ----
// Zoom waiting room: specific text strings appear in DOM (no unique CSS class)
export const zoomWaitingRoomTexts = [
  'Please wait, the meeting host will let you in soon.',
  'Please wait',
  'Waiting for the host to start this meeting',
  'Waiting for the host to start the meeting',
  'waiting room',
  'Waiting Room',
  'Host has joined. We\'ve let them know you\'re here',
];
// The entries above that only the waiting room shows. The rest are generic phrases that Zoom also
// uses inside a meeting.
export const zoomLobbySentences = [
  'Please wait, the meeting host will let you in soon.',
  'Waiting for the host to start this meeting',
  'Waiting for the host to start the meeting',
  'Host has joined. We\'ve let them know you\'re here',
];

// ---- Removal / end-of-meeting indicators ----
// Modal: <div class="zm-modal-body-title">This meeting has been ended by host</div>
export const zoomMeetingEndedModalSelector = '.zm-modal-body-title';
// Zoom's own notices over the call, and where it shows what people write: the message list and each message.
// removal.ts reads the texts below only in the first while the call stands, and never in the second.
export const zoomNoticeSelectors = ['.zm-modal', '.ReactModal__Content', '[role="dialog"]', '[role="alertdialog"]'];
export const zoomChatSelectors = [
  '[aria-label="Chat Message List"]',
  '.chat-virtuoso-wrapper',
  '#chat-list-content',
  '[class*="chat-list"]',
  '[class*="chat-message-list"]',
  '.new-chat-message__container',
];
// How the title of one more such modal starts, in lower case: "Joining Meeting Timeout or Browser restriction". Zoom shows
// it when the bot is not in the call, over a page that already has the Leave button (seen 2026-12-27 on a waiting room whose
// meeting had ended). It does not say which of the two it was.
export const zoomNotInCallTitle = 'joining meeting timeout';
// The windows that cover the page. A plain [role="dialog"] is not among them: a panel beside the call can be one.
export const zoomWindowSelectors = ['.zm-modal', '.ReactModal__Content', '[role="alertdialog"]', '[aria-modal="true"]'];
// Lower-case words of the windows that Zoom shows over a running call: the muted microphone, AI Companion, the tip on
// hardware acceleration, the recording notice and the choice of audio. Any other window means "not in yet" (admission.ts).
export const zoomHarmlessWindowTexts = [
  'mic is muted',
  'ai companion',
  'acceleration',
  'being recorded',
  'join audio by computer',
  'continue without microphone and camera',
];
export const zoomRemovalTexts = [
  'This meeting has been ended by host',
  'removed from the meeting',
  'meeting has ended',
  'Meeting has ended',
  'ended by the host',
  'You have been removed',
  'host ended the meeting',
];

// ---- Post-Join anti-bot wall ----
// Zoom may serve a hard anti-bot wall AFTER the bot clicks Join
// (the admission phase), instead of the waiting room or the meeting:
//   "We detected you may be a bot. Automated bots aren't allowed to join this
//    meeting or webinar and must use Zoom RTMS. … Sign in to join" + reCAPTCHA.
// It came from datacenter AND residential IPs on one meeting, so it is NOT IP
// reputation; what else decides it is not known (admission.ts). The path the
// wall points to (Zoom RTMS) is a server-side API that Vexa has no connection to,
// so the honest outcome is to detect this and fail fast (reason:
// zoom_requires_rtms), NOT to attempt evasion. Case-insensitive substring match.
// "Sign in to join" is on the wall too, but alone it is a meeting that admits only
// signed-in users (zoomAuthRequiredTexts), so it is not in this list.
export const zoomBotBlockTexts = [
  "automated bots aren't allowed",
  "automated bots aren’t allowed", // curly apostrophe variant Zoom renders
  "must use Zoom RTMS",
  "detected you may be a bot",
];

// ---- Leave dialog (after clicking Leave button) ----
// Verified from live DOM: the "Leave Meeting" button has class leave-meeting-options__btn--danger
// aria-label is empty so text-based selectors are unreliable; use the CSS class directly
export const zoomLeaveConfirmSelector = 'button.leave-meeting-options__btn--danger';

// Run inside the page as plain CSS; the validity check reads this list.
export const browserContextSelectorArrays: string[] = ['zoomMicButtonSelectors', 'zoomNoticeSelectors', 'zoomWindowSelectors', 'zoomCookieBannerSelectors', 'zoomChatSelectors'];
