import { Page } from "playwright";
import { log } from "../_host";
import { noticeSelector } from "../shared/notice";
import { teamsCallControlsSelector, teamsChatSelectors, teamsRemovalIndicators } from "./selectors";

/** Reads in a row that must show the removal, so that text on its way in or out of the page is not one. */
const REMOVAL_READS = 2;

// Function to check if bot has been removed from the meeting
export async function checkForTeamsRemoval(page: Page): Promise<boolean> {
  try {
    const inCall = await page.locator(teamsCallControlsSelector).first().isVisible().catch(() => false);
    const notice = page.locator(noticeSelector(teamsChatSelectors, inCall));
    // Check for removal indicators
    for (const selector of teamsRemovalIndicators) {
      try {
        const element = page.locator(selector).and(notice).first();
        if (await element.isVisible()) {
          log(`🚨 Teams removal detected: Found removal indicator "${selector}"`);
          return true;
        }
      } catch (e) {
        // Continue checking other selectors
        continue;
      }
    }
    return false;
  } catch (error: any) {
    log(`Error checking for Teams removal: ${error.message}`);
    return false;
  }
}

// Start periodic removal monitoring from Node.js side
export function startTeamsRemovalMonitor(page: Page, onRemoval?: () => void | Promise<void>): () => void {
  log("Starting periodic Teams removal monitoring...");
  let removalDetected = false;
  let consecutiveHits = 0;

  const removalCheckInterval = setInterval(async () => {
    try {
      consecutiveHits = (await checkForTeamsRemoval(page)) ? consecutiveHits + 1 : 0;
      if (consecutiveHits >= REMOVAL_READS && !removalDetected) {
        removalDetected = true; // Prevent duplicate detection
        log("🚨 Teams removal detected from Node.js side. Initiating graceful shutdown...");
        clearInterval(removalCheckInterval);

        try {
          // Attempt to click Rejoin/Dismiss to close the modal gracefully
          await page.evaluate(() => {
            const clickIfVisible = (el: HTMLElement | null) => {
              if (!el) return;
              const rect = el.getBoundingClientRect();
              const cs = getComputedStyle(el);
              if (rect.width > 0 && rect.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden') {
                el.click();
              }
            };
            const btns = Array.from(document.querySelectorAll('button')) as HTMLElement[];
            for (const b of btns) {
              const t = (b.textContent || b.innerText || '').trim().toLowerCase();
              const a = (b.getAttribute('aria-label') || '').toLowerCase();
              if (t === 'dismiss' || a.includes('dismiss')) { clickIfVisible(b); break; }
            }
          });
        } catch {}

        // Signal removal to caller
        try { await onRemoval?.(); } catch {}
      }
    } catch (error: any) {
      log(`Error during removal check: ${error.message}`);
    }
  }, 1500);

  // Return cleanup function
  return () => {
    clearInterval(removalCheckInterval);
  };
}
