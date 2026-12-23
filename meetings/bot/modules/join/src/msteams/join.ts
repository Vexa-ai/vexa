/**
 * Enter a Microsoft Teams meeting as an anonymous guest: open the link, reach the pre-join
 * screen, set it up, press "Join now". The function returns once the join was asked for;
 * whether the bot was let in is admission.ts.
 *
 * The join only enters and observes. Recording hooks belong to the embedder, which installs
 * its page scripts before calling this.
 */
import { Page } from "playwright";
import { log, callJoiningCallback, BotConfig } from "../_host";
import { checkUiLocale } from "../shared/ui-locale";
import { gotoMeetingPage } from "../shared/navigation";
import { authRedirectError, isMicrosoftLoginUrl, meetingOriginHost, redactUrl } from "./auth-redirect";
import { watchTeamsAnonymousRefusal } from "./anonymous-refusal";
import { pressJoinNow, clearAvConfirmAfterJoinNow, assertLeftPreJoin, muteMicrophone } from "./join-now";
import { waitForTeamsPreJoinReadiness, clickContinueOnThisBrowser } from "./prejoin-ready";
import { turnCameraOff, setDisplayName, selectComputerAudio } from "./prejoin-setup";

/** How long the anonymous pre-join screen may take to appear. */
const PREJOIN_READY_TIMEOUT_MS = 45000;

/**
 * Join the meeting at `meetingUrl` under the name `botName`. Throws TeamsJoinRedirectError when the
 * link leads to a sign-in page or away from the meeting, and TeamsPreJoinBlockedError when Teams keeps
 * "Join now" disabled or the button cannot be pressed.
 */
export async function joinMicrosoftTeams(
  page: Page,
  meetingUrl: string,
  botName: string,
  botConfig: BotConfig
): Promise<void> {
  // Step 1: Navigate to Teams meeting.
  // Logged REDACTED (origin + path): a Teams short link carries the meeting passcode in its
  // `?p=` query, and bot logs are read by humans and shipped off-box. Same rule the redirect
  // errors already follow — the query is dropped whole rather than filtered key by key.
  log(`Step 1: Navigating to Teams meeting: ${redactUrl(meetingUrl)}`);
  watchTeamsAnonymousRefusal(page);
  await gotoMeetingPage(page, meetingUrl, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(500);

  // Fix 2: Propagate JOINING callback failure — bot must NOT proceed if server rejected
  await callJoiningCallback(botConfig);
  log("Joining callback sent successfully");

  // Step 1b: the navigation landed somewhere. If that somewhere is the Microsoft sign-in host,
  // stop here — every step below hunts for pre-join controls that a sign-in page does not have,
  // and each one of them "succeeds" quietly by continuing.
  if (isMicrosoftLoginUrl(page.url())) throw authRedirectError(page.url());
  await checkUiLocale(page, "teams", "pre-join");
  const requestedHost = meetingOriginHost(meetingUrl);

  await clickContinueOnThisBrowser(page);
  log("Step 2.5: Waiting for Teams pre-join controls...");
  await waitForTeamsPreJoinReadiness(page, PREJOIN_READY_TIMEOUT_MS, requestedHost);

  // The pre-join screen is set up before "Join now": camera, name, audio.
  await turnCameraOff(page);
  await setDisplayName(page, botName);
  await selectComputerAudio(page);

  const pressFailed = await pressJoinNow(page, botName);
  await clearAvConfirmAfterJoinNow(page);
  if (pressFailed) await assertLeftPreJoin(page, botName);
  await muteMicrophone(page);
}
