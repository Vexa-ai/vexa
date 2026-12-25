/**
 * Press "Join now" and get past what Teams shows right after it.
 *
 * A visible "Join now" that stays disabled means Teams refused the pre-join (most often the
 * display name): the join stops with TeamsPreJoinBlockedError and the button is never clicked.
 * One that is enabled and cannot be pressed stops the join the same way (assertLeftPreJoin).
 * Without these checks the button would later be read as a lobby.
 */
import { Page } from "playwright";
import { log, joinPolicy } from "../_host";
import {
  dismissTeamsAvConfirmModal, clearAvConfirmModalAndRejoin, isTeamsAvConfirmModalVisible,
} from "./modals";
import { TeamsPreJoinBlockedError } from "./prejoin-blocked";
import { teamsJoinButtonSelectors, teamsLobbyTextSelector, teamsMicOffSelector } from "./selectors";

/** In-page read of Teams' own pre-join validation text (plain string: runs in the browser). */
const READ_TEAMS_PREJOIN_VALIDATION = `(() => {
  const text = (document.body && document.body.innerText) || "";
  const line = text.split("\\n").map((l) => l.trim()).find((l) => /can only include/i.test(l));
  return line ? line.slice(0, 200) : null;
})()`;

async function isLocatorEnabled(locator: any): Promise<boolean> {
  // A stand-in Page without isEnabled cannot report a disabled button; treat it as enabled so
  // only positive evidence (a real disabled button) stops the join.
  if (typeof locator?.isEnabled !== "function") return true;
  try {
    return await locator.isEnabled();
  } catch {
    return true;
  }
}

/**
 * The pre-join gate (#1780). A visible "Join now" that stays DISABLED after the display name was
 * entered means Teams refused the name (or something else on the pre-join): the bot cannot join.
 * Throw a typed terminal naming it, instead of letting the click time out quietly and the
 * admission wait read that visible button as a lobby. See prejoin-blocked.ts.
 *
 * The AV-confirm modal (#467) can also hold the button disabled; it is dismissed here before the
 * verdict, so only a button that is still disabled with nothing left to dismiss stops the join.
 * Teams enables the button within a frame of a valid name; joinNowEnableTimeoutMs only absorbs a slow render.
 */
export async function assertTeamsJoinNowEnabled(page: Page, joinNowButton: any, botName: string): Promise<void> {
  const start = Date.now();
  while (true) {
    if (await isLocatorEnabled(joinNowButton)) return;
    if (Date.now() - start >= joinPolicy().teams.joinNowEnableTimeoutMs) break;
    await dismissTeamsAvConfirmModal(page);
    await page.waitForTimeout(500);
  }
  let teamsMessage: string | null = null;
  try {
    const read = await page.evaluate(READ_TEAMS_PREJOIN_VALIDATION);
    teamsMessage = typeof read === "string" && read ? read : null;
  } catch {}
  const err = new TeamsPreJoinBlockedError(botName, teamsMessage);
  log(`❌ ${err.message}`);
  throw err;
}

/** How long one try to press a visible "Join now" lasts before the page is looked at again. */
const PRESS_TRY_MS = 3000;
/** How long the tries go on in all. */
const PRESS_TOTAL_MS = 30000;

/** A press of "Join now" that did not go through at the first try. */
export interface PressTrouble {
  /** Whether a later try went through. */
  pressed: boolean;
  /** The browser's own reason for the last try that failed. */
  reason: string;
}

/**
 * Press a visible, enabled "Join now". The AV-confirm modal can open over it at any moment and then
 * swallows the press, so each try is short and the modal is cleared between tries. Returns null when
 * the first press went through.
 */
async function pressVisibleJoinNow(page: Page, joinNowButton: any): Promise<PressTrouble | null> {
  const start = Date.now();
  let reason: string | null = null;
  while (true) {
    try {
      await joinNowButton.click({ timeout: PRESS_TRY_MS });
      return reason === null ? null : { pressed: true, reason };
    } catch (error: any) {
      // Gone from the screen: the press took, although it was reported as failed.
      if (!(await joinNowButton.isVisible().catch(() => false))) return null;
      // Keep Playwright's reason: "not found" and "found but not clickable" read the same otherwise.
      reason = String(error?.message || error).split("\n")[0];
      if (Date.now() - start >= PRESS_TOTAL_MS) return { pressed: false, reason };
    }
    await dismissTeamsAvConfirmModal(page);
    await page.waitForTimeout(500);
  }
}

/** Press "Join now", or the generic join button when "Join now" is not shown. A visible button that stays disabled throws
 *  TeamsPreJoinBlockedError; one that is not found is logged and left to the admission check. Returns null when the
 *  first press went through or there was no "Join now"; otherwise what assertLeftPreJoin has to look into. */
export async function pressJoinNow(page: Page, botName: string): Promise<PressTrouble | null> {
  log("Step 6: Clicking 'Join now' to enter the meeting...");
  // Use the more specific "Join now" selector first to avoid ambiguity
  const joinNowButton = page.locator('button:has-text("Join now")').first();
  let trouble: PressTrouble | null = null;
  if (await joinNowButton.isVisible().catch(() => false)) {
    // Present but disabled is not "not found": it is Teams refusing the pre-join. Terminal (#1780).
    await assertTeamsJoinNowEnabled(page, joinNowButton, botName);
    trouble = await pressVisibleJoinNow(page, joinNowButton);
    if (trouble && !trouble.pressed) {
      log(`⚠️ 'Join now' could not be pressed (${trouble.reason})`);
      return trouble;
    }
    log("✅ Clicked 'Join now' button");
  } else {
    try {
      // Fall back to generic join selectors
      const fallbackJoinButton = page.locator(teamsJoinButtonSelectors.join(', ')).first();
      await fallbackJoinButton.waitFor({ timeout: 10000 });
      await fallbackJoinButton.click();
      log("✅ Clicked join button (fallback selector)");
    } catch (error: any) {
      const reason = String(error?.message || error).split("\n")[0];
      log(`⚠️ Join button not found or not clickable — bot may not be able to enter the meeting (${reason})`);
      return null;
    }
  }
  // Brief wait for Teams to start processing the join request
  await page.waitForTimeout(1000);
  return trouble;
}

/**
 * After a press of "Join now" that failed at first: is the bot still on the pre-join screen? Teams keeps
 * the button on screen while it connects, so after a press that went through the page gets
 * transitionTimeoutMs to show the lobby or the meeting, or to drop the button. When it does not, or when
 * no press went through (`pressedLater` false), the button is pressed once more. When that changes nothing
 * either, no host was ever asked, and the join ends instead of waiting in a lobby that does not exist.
 */
export async function assertLeftPreJoin(page: Page, botName: string, pressedLater = false): Promise<void> {
  const joinNow = page.locator('button:has-text("Join now")').first();
  const onPreJoin = () => joinNow.isVisible().catch(() => false);
  const leaves = async (): Promise<boolean> => {
    const start = Date.now();
    while ((await onPreJoin()) && !(await isInLobbyOrMeeting(page))) {
      if (Date.now() - start >= joinPolicy().teams.transitionTimeoutMs) return false;
      await page.waitForTimeout(500);
    }
    return true;
  };

  if (!(await onPreJoin())) return;
  if (pressedLater && (await leaves())) return;
  let reason = "the page did not change after the press";
  try {
    await joinNow.click({ timeout: joinPolicy().teams.joinNowRetryTimeoutMs });
    log("✅ Clicked 'Join now' button once more");
    if (await leaves()) return;
  } catch (error: any) {
    if (!(await onPreJoin())) return;
    reason = String(error?.message || error).split("\n")[0];
  }
  const err = new TeamsPreJoinBlockedError(botName, null, reason);
  log(`❌ ${err.message}`);
  throw err;
}

const isLobbyShown = (page: Page): Promise<boolean> =>
  page.locator(teamsLobbyTextSelector).first().isVisible().catch(() => false);

const isLeaveShown = (page: Page): Promise<boolean> =>
  page
    .locator('button[id="hangup-button"], button[aria-label="Leave"], button[data-tid="hangup-main-btn"]')
    .first()
    .isVisible()
    .catch(() => false);

const isInLobbyOrMeeting = async (page: Page): Promise<boolean> =>
  (await isLobbyShown(page)) || (await isLeaveShown(page));

/** After the click Teams may ask "Are you sure you don't want audio or video?". Clear it and press "Join now" again, until the
 *  lobby or the meeting is on screen. Returns whether such a press went through. */
export async function clearAvConfirmAfterJoinNow(page: Page): Promise<boolean> {
  log("Step 6c: Handling post-join AV-confirmation modal (if shown)...");
  let pressed = false;
  const avModalTries = joinPolicy().teams.avModalTries;
  for (let attempt = 0; attempt < avModalTries; attempt++) {
    const outcome = await clearAvConfirmModalAndRejoin(page);
    if (outcome === "rejoined") pressed = true;

    // Stop as soon as we've left pre-join: lobby reached or already admitted.
    const inLobby = await isLobbyShown(page);
    const admitted = await isLeaveShown(page);
    const modalStillThere = await isTeamsAvConfirmModalVisible(page);
    if (inLobby || admitted || (outcome === "absent" && !modalStillThere)) {
      if (inLobby) log("✅ Reached Teams lobby after Join now");
      if (admitted) log("✅ Admitted to Teams meeting after Join now");
      break;
    }
    await page.waitForTimeout(1000);
  }
  return pressed;
}

/** True when the meeting toolbar shows the microphone switched off. */
function micShownOff(page: Page): Promise<boolean> {
  return page.locator(teamsMicOffSelector).first().isVisible().catch(() => false);
}

/**
 * Mute the microphone. A bot that speaks unmutes only while it speaks.
 *
 * The shortcut is a toggle, so it is not pressed on a microphone the toolbar shows as off. A page without
 * that button (the lobby) gets the press. The button is read again and the log says what it showed.
 */
export async function muteMicrophone(page: Page): Promise<void> {
  if (await micShownOff(page)) {
    log("Step 6b: mic is already off, shortcut not pressed");
    return;
  }
  try {
    await page.keyboard.press("Control+Shift+M");
    await page.waitForTimeout(200);
  } catch {
    log("Step 6b: could not press the mute shortcut");
    return;
  }
  log(`Step 6b: mute shortcut pressed; ${await micShownOff(page) ? "mic shown off" : "mic not shown off"}`);
}
