/**
 * One knock on a Google Meet: open the meeting, pass the lobby as a guest or as a signed-in account,
 * and press the button that asks to join.
 *
 * It ends at the click. Whether the bot gets in is admission.ts; knocking again when Meet refuses is
 * refusal.ts.
 */
import { Page } from "playwright";
import { log, callJoiningCallback, BotConfig } from "../_host";
import { checkpoint } from "../shared/checkpoint";
import { PINNED_UI_LOCALE, checkUiLocale } from "../shared/ui-locale";
import { gotoMeetingPage } from "../shared/navigation";
import { watchGoogleJoinRefusal, throwIfGoogleJoinRefused } from "./refusal";
import { throwIfGoogleMeetingNotFound, watchGoogleMeetingNotFound } from "./not-found";
import { passGuestLobby } from "./guest-lobby";
import { openLobbyInput } from "./lobby-input";
import { observedPageContext } from "./lobby-wait";
import { passSignedInLobby } from "./signed-in-lobby";

/**
 * Append `?hl=<lang>` to the Meet URL so the lobby renders in the pinned English
 * UI (#856). This is the lever that matters specifically on the
 * BOT_AUTHENTICATED path: a signed-in Google account's own language preference
 * otherwise wins over the browser's --lang/context locale. `hl` takes the bare
 * language subtag (en-US → en). An existing `hl` on the caller's URL is
 * preserved (never overridden). A malformed URL is returned unchanged.
 */
export function withPinnedMeetLocale(meetingUrl: string, locale: string): string {
  const hl = (locale.split("-")[0] || locale).trim();
  if (!hl) return meetingUrl;
  try {
    const u = new URL(meetingUrl);
    if (!u.searchParams.has("hl")) u.searchParams.set("hl", hl);
    return u.toString();
  } catch {
    return meetingUrl;
  }
}

export async function joinGoogleMeeting(
  page: Page,
  meetingUrl: string,
  botName: string,
  botConfig: BotConfig
): Promise<void> {
  // Before navigating: Meet can refuse the join during the lobby load or on the click, and
  // answers on the network first (refusal.ts). Every lobby wait below stops on that refusal, and on
  // Meet's answer that no such meeting exists (not-found.ts).
  watchGoogleJoinRefusal(page);
  watchGoogleMeetingNotFound(page);
  const refused = (stage: string) => async () => {
    await throwIfGoogleMeetingNotFound(page, meetingUrl, stage);
    await throwIfGoogleJoinRefused(page, stage);
  };
  const navUrl = withPinnedMeetLocale(meetingUrl, PINNED_UI_LOCALE);
  // Meet's first page can take longer than Playwright's 30 s to parse on a cold, busy host. An answered
  // navigation is enough to go on: every step below waits for its own control.
  await gotoMeetingPage(page, navUrl, { waitUntil: "commit", timeout: 60_000 });
  await page.waitForLoadState("domcontentloaded", { timeout: 30_000 })
    .catch(() => log("Meet's page is still loading after 30 s; going on to wait for the lobby"));
  await page.bringToFront();

  // Take screenshot after navigation
  await checkpoint(page, "0-after-navigation");

  // --- Call joining callback to notify meeting-api that bot is joining ---
  // Fix 2: Propagate JOINING callback failure — bot must NOT proceed if server rejected
  await callJoiningCallback(botConfig);
  log("Joining callback sent successfully");

  // Brief wait for page elements to settle (networkidle already ensures page loaded)
  await page.waitForTimeout(1000);
  await throwIfGoogleMeetingNotFound(page, meetingUrl, "after navigation");

  // The lobby must render in the pinned English; a page that does not (a signed-in
  // account's own language) is reported as ui_locale_mismatch (shared/ui-locale.ts).
  log(`Lobby locale (#856): ${await observedPageContext(page)}`);
  await checkUiLocale(page, "google_meet", "lobby");

  const input = await openLobbyInput(page, botConfig);
  if (botConfig.authenticated) await passSignedInLobby(page, meetingUrl, input, refused);
  else await passGuestLobby(page, botName, input, refused);
}
