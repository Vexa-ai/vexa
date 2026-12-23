/**
 * What the bot looks for on the pre-join lobby: the name field, the guest step, the mute toggles and
 * the one button that asks to join.
 *
 * Order is authoritative: the join flow resolves each list top-down on every poll, so an earlier
 * entry always beats a later one on the same page.
 */

// Google Meet UI interaction selectors.
//
// ORDER IS AUTHORITATIVE: lobby-wait.ts resolves these lists top-down on every poll,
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
// not lucky. `findLobbyPrimaryCta` in lobby-cta-scan.ts still scans, but only as a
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
// one as text only. Consumed by `findLobbyPrimaryCta` in lobby-cta-scan.ts, which runs in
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
