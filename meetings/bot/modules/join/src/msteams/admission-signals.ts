/**
 * The four things the page can say about admission, each read once: a Leave button (in), the
 * lobby text (waiting), the pre-join "Join now" button (not through yet), a denial (refused).
 *
 * These only read the page. They send nothing to the host and decide nothing; admission.ts
 * turns them into a verdict.
 */
import { Page } from "playwright";
import { log } from "../_host";
import {
  teamsRejectionIndicators, teamsInitialAdmissionIndicators, teamsLobbyTextSelector,
  teamsJoinButtonSelectors,
} from "./selectors";

// Function to check if bot has been rejected from the meeting
export async function checkForTeamsRejection(page: Page): Promise<boolean> {
  try {
    // Check for rejection indicators
    for (const selector of teamsRejectionIndicators) {
      try {
        const element = await page.locator(selector).first();
        if (await element.isVisible()) {
          log(`🚨 Teams admission rejection detected: Found rejection indicator "${selector}"`);
          return true;
        }
      } catch (e) {
        // Continue checking other selectors
        continue;
      }
    }
    return false;
  } catch (error: any) {
    log(`Error checking for Teams rejection: ${error.message}`);
    return false;
  }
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
