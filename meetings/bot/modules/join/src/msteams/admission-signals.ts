/**
 * The things the page can say about admission, each read once: a Leave button (in), the lobby
 * text (waiting), the pre-join "Join now" button (not through yet), a denial (refused), and
 * Teams' own failed join.
 *
 * These only read the page. They send nothing to the host and decide nothing; admission.ts
 * turns them into a verdict.
 */
import { Page } from "playwright";
import { log } from "../_host";
import { type AdmissionOutcome } from "../shared/admission";
import {
  teamsRejectionIndicators, teamsJoinFailureIndicators, teamsInitialAdmissionIndicators, teamsLobbyTextSelector,
  teamsJoinButtonSelectors,
} from "./selectors";

/** The first of `selectors` on screen, or null. A selector that cannot be read counts as absent. */
async function firstShown(page: Page, selectors: string[]): Promise<string | null> {
  for (const selector of selectors) {
    try {
      if (await page.locator(selector).first().isVisible()) return selector;
    } catch { /* the next one */ }
  }
  return null;
}

/**
 * Whether the page refuses the bot: 'denial' when the host said no, 'join_failure' when Teams itself says the
 * join failed, null when neither shows.
 */
export async function checkForTeamsRejection(page: Page): Promise<Extract<AdmissionOutcome, "denial" | "join_failure"> | null> {
  const denied = await firstShown(page, teamsRejectionIndicators);
  if (denied) {
    log(`🚨 Teams admission rejection detected: Found rejection indicator "${denied}"`);
    return "denial";
  }
  const failed = await firstShown(page, teamsJoinFailureIndicators);
  if (failed) {
    log(`Teams join failure detected: Found failure indicator "${failed}"`);
    return "join_failure";
  }
  return null;
}

// Helper function to check for any visible and enabled Leave button
export async function checkForAdmissionIndicators(page: Page): Promise<boolean> {
  for (const selector of teamsInitialAdmissionIndicators) {
    try {
      const element = page.locator(selector).first();
      const isVisible = await element.isVisible();
      if (isVisible) {
        const isDisabled = await element.getAttribute('aria-disabled');
        if (isDisabled !== 'true') {
          log(`✅ Found admission indicator: ${selector}`);
          return true;
        }
      }
    } catch (error) {
      // Continue to next selector if this one fails
      continue;
    }
  }
  return false;
}

// Silent admission check (doesn't send callbacks) - used for verification
export async function checkForTeamsAdmissionSilent(page: Page): Promise<boolean> {
  // Just check indicators without sending any callbacks
  return await checkForAdmissionIndicators(page);
}

/** The lobby text is on screen. A page that cannot be read throws. */
export async function isLobbyTextVisible(page: Page): Promise<boolean> {
  return await page.locator(teamsLobbyTextSelector).first().isVisible();
}

/** The pre-join "Join now" button is on screen: the join has not gone through yet. */
export async function isJoinNowVisible(page: Page): Promise<boolean> {
  for (const selector of teamsJoinButtonSelectors.filter(sel => sel.includes('Join now'))) {
    try {
      if (await page.locator(selector).isVisible()) return true;
    } catch {}
  }
  return false;
}
