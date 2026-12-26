/**
 * Google Meet has no meeting for the code in the link.
 *
 * Meet renders its own "Check your meeting code" screen for a well-formed code that resolves to
 * nothing, and redirects a malformed code to its error page. Neither shows a join button or a name
 * field, so without this check the bot waits out a lobby budget and reports a generic join failure,
 * which the control plane answers with another bot on the same dead link.
 *
 * The network says it first: MeetingSpaceService/ResolveMeetingSpace answers 404 while the lobby loads,
 * and the page throws a DisconnectedError with the same start-up code. A guest's page can stay without
 * the screen, so both are read as well (watchGoogleMeetingNotFound).
 *
 * All signals are Meet's own codes, never its wording: the copy changes and is translated. Any
 * OTHER code on any of them is left alone, because the same screen also carries the flaky refusal
 * (refusal.ts), which another knock can pass.
 */
import { Page } from "playwright";
import { log } from "../_host";
import { AdmissionError } from "../shared/admission";
import { redactMeetingUrl } from "../shared/url-redaction";

/** The start-up code Meet's error screen carries when the meeting space does not exist. */
export const googleMeetingNotFoundSelector = '[data-startup-code="217"]';
/** The `sc` of the error page Meet redirects a malformed code to. */
const MALFORMED_CODE_SC = "232";

/** The call that looks the meeting up. 404 is "no such meeting"; its 403 is the flaky refusal (refusal.ts). */
const RESOLVE_MEETING_RPC = /MeetingSpaceService\/ResolveMeetingSpace/;
/** The start-up code as Meet's own error carries it. Some builds of the page throw it without the text. */
const NOT_FOUND_ERROR = /DisconnectedError[\s\S]*\bStartupCode\s*[=:]\s*217\b/i;

// Per page: what Meet answered or threw. A page opens one meeting, so it is never reset.
const notFound = new WeakMap<object, string>();
const watched = new WeakSet<object>();

/** Listen for Meet saying that the meeting does not exist. Once per page, before it opens the meeting. */
export function watchGoogleMeetingNotFound(page: Page): void {
  if (watched.has(page) || typeof (page as any).on !== "function") return;
  watched.add(page);
  page.on("response", (response) => {
    try {
      if (response.status() === 404 && RESOLVE_MEETING_RPC.test(response.url())) {
        notFound.set(page, "Meet knows no meeting with this code (ResolveMeetingSpace answered HTTP 404)");
      }
    } catch { /* a response we cannot read is not evidence */ }
  });
  page.on("pageerror", (error) => {
    if (NOT_FOUND_ERROR.test(`${error?.name}: ${error?.message}`)) {
      notFound.set(page, "Meet knows no meeting with this code (start-up code 217)");
    }
  });
}

/** Why this page says the meeting does not exist, or null. An unreadable page is never evidence. */
export async function checkForGoogleMeetingNotFound(page: Page): Promise<string | null> {
  const told = notFound.get(page);
  if (told) return told;
  try {
    const url = new URL(page.url());
    if (url.hostname === "meet.google.com" && url.pathname === "/_meet/whoops"
      && url.searchParams.get("sc") === MALFORMED_CODE_SC) return "Meet does not accept the meeting code";
  } catch { /* no readable address: the screen still gets its check */ }
  try {
    // Visible, not merely present: Meet can keep a closed screen in the document.
    if (await page.locator(googleMeetingNotFoundSelector).first().isVisible()) return "Meet knows no meeting with this code";
  } catch { /* unreadable page */ }
  return null;
}

/** End the join as `meeting_not_found`: a definitive answer, so no lobby wait and no new bot. */
export async function throwIfGoogleMeetingNotFound(page: Page, meetingUrl: string, context: string): Promise<void> {
  const why = await checkForGoogleMeetingNotFound(page);
  if (!why) return;
  log(`🚫 Google Meet: ${why} (${context})`);
  throw new AdmissionError("meeting_not_found", `Google Meet meeting not found: ${why} (${redactMeetingUrl(meetingUrl.split(/[?#]/)[0])})`);
}
