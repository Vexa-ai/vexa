/**
 * Get from the opened meeting link to the anonymous pre-join screen, clearing what Teams puts
 * in the way: the "Continue on this browser" choice, the "Continue without audio or video"
 * dialog and the microphone/camera permission gate.
 *
 * Trap: Teams can send the page to the Microsoft sign-in host at any moment of the wait, so
 * the wait watches the address as well as the screen.
 */
import { Page } from "playwright";
import { log, joinPolicy } from "../_host";
import {
  teamsContinueButtonSelectors, teamsContinueWithoutMediaSelectors,
  teamsVideoOptionsButtonSelectors, teamsNameInputSelectors, teamsComputerAudioRadioSelectors,
} from "./selectors";
import { authRedirectError, classifyNonMeetingUrl, isMicrosoftLoginUrl, redactUrl } from "./auth-redirect";

// NOTE vs the monolith: the WebRTC remote-audio hook and the voice-agent
// virtual-camera flow are RECORDING/HOST concerns and stay outside this brick.
// An embedder that records installs its own page.addInitScript BEFORE calling
// joinMicrosoftTeams — the join layer only enters and observes.

async function warmUpTeamsMediaDevices(page: Page): Promise<void> {
  try {
    const result = await page.evaluate(async () => {
      try {
        if (!navigator.mediaDevices?.getUserMedia) {
          return "getUserMedia unavailable";
        }
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: true });
        const tracks = stream.getTracks();
        tracks.forEach((track) => track.stop());
        return `media warm-up success (tracks=${tracks.length})`;
      } catch (err: any) {
        return `media warm-up failed: ${err?.message || err}`;
      }
    });
    log(`[Teams Join] ${result}`);
  } catch (err: any) {
    log(`[Teams Join] Media warm-up evaluate failed: ${err?.message || err}`);
  }
}

/**
 * Wait for the anonymous pre-join screen.
 *
 * The loop watches the URL as well as the DOM: Teams can bounce the meetup-join to the Microsoft
 * sign-in host at any point (it is a client-side navigation, so it happens mid-wait as readily as
 * before the first tick). A sign-in page is terminal on sight — waiting out the timeout there
 * buys nothing but a misleading "pre-join readiness" verdict on a page that has no pre-join.
 *
 * `requestedHost` is the host of the meeting link we were asked to open. A readiness timeout is
 * terminal when the page ended up on neither that host nor a Teams host — there is no pre-join to
 * be slow. Timing out ON one of those hosts stays advisory: a genuinely slow Teams pre-join is a
 * thing, and the later steps still get their chance at it.
 */
export async function waitForTeamsPreJoinReadiness(
  page: Page,
  timeoutMs: number,
  requestedHost: string | null,
): Promise<boolean> {
  const start = Date.now();
  let mediaWarmupAttempted = false;
  let continueClickAttempts = 0;
  let continueWithoutMediaClickAttempts = 0;

  while (Date.now() - start < timeoutMs) {
    if (isMicrosoftLoginUrl(page.url())) throw authRedirectError(page.url());

    // v0.10.5 — "Continue without audio or video" confirmation modal.
    // Teams renders this BEFORE the prejoin name input when Chromium's
    // media-permission state is "denied". The modal is intermittent
    // (depends on permission cache state at page boot) but when it
    // appears it BLOCKS the prejoin from rendering — Join now never
    // enables until the modal is dismissed. Click through it eagerly
    // so the prejoin can proceed.
    const continueWithoutMediaSelector = teamsContinueWithoutMediaSelectors.join(", ");
    const continueWithoutMediaVisible = await page
      .locator(continueWithoutMediaSelector)
      .first()
      .isVisible()
      .catch(() => false);
    if (continueWithoutMediaVisible && continueWithoutMediaClickAttempts < 3) {
      continueWithoutMediaClickAttempts += 1;
      log(
        `ℹ️ "Continue without audio or video" modal detected, clicking through ` +
        `(attempt ${continueWithoutMediaClickAttempts})...`,
      );
      try {
        await page.locator(continueWithoutMediaSelector).first().click({ timeout: 5000 });
        log('✅ Dismissed "Continue without audio or video" modal');
      } catch (err: any) {
        log(`ℹ️ Could not click "Continue without audio or video": ${err?.message || err}`);
      }
      await page.waitForTimeout(500);
      continue;
    }

    const joinNowVisible = await page.locator('button:has-text("Join now"), [aria-label*="Join now"]').first().isVisible().catch(() => false);
    const cancelVisible = await page.locator('button:has-text("Cancel"), [aria-label*="Cancel"]').first().isVisible().catch(() => false);
    const nameInputVisible = await page.locator(teamsNameInputSelectors.join(", ")).first().isVisible().catch(() => false);
    const cameraControlVisible = await page
      .locator([
        'button[aria-label="Turn on video"]',
        'button[aria-label="Turn off video"]',
        'button[aria-label="Turn on camera"]',
        'button[aria-label="Turn off camera"]',
        'button[aria-label="Turn camera on"]',
        'button[aria-label="Turn camera off"]',
        ...teamsVideoOptionsButtonSelectors
      ].join(", "))
      .first()
      .isVisible()
      .catch(() => false);
    const computerAudioVisible = await page.locator(teamsComputerAudioRadioSelectors.join(", ")).first().isVisible().catch(() => false);

    if (joinNowVisible || (cancelVisible && (nameInputVisible || cameraControlVisible || computerAudioVisible))) {
      log("✅ Teams pre-join controls are ready");
      return true;
    }

    const continueVisible = await page.locator(teamsContinueButtonSelectors[0]).first().isVisible().catch(() => false);
    if (continueVisible && continueClickAttempts < 2) {
      continueClickAttempts += 1;
      log(`ℹ️ Continue button still visible, clicking again (attempt ${continueClickAttempts})...`);
      try {
        await page.locator(teamsContinueButtonSelectors[0]).first().click();
      } catch {}
      await page.waitForTimeout(500);
      continue;
    }

    const permissionGateVisible = await page
      .locator('text=/Select Allow to let Microsoft Teams use your mic and camera/i')
      .first()
      .isVisible()
      .catch(() => false);
    if (permissionGateVisible && !mediaWarmupAttempted) {
      mediaWarmupAttempted = true;
      log("ℹ️ Teams permission gate detected on light-meetings page; running media warm-up...");
      await warmUpTeamsMediaDevices(page);
    }

    await page.waitForTimeout(300);
  }

  const finalUrl = page.url();
  const offMeeting = classifyNonMeetingUrl(finalUrl, requestedHost);
  if (offMeeting) throw offMeeting;
  log(`⚠️ Timed out waiting for Teams pre-join readiness after ${timeoutMs}ms (url=${redactUrl(finalUrl)})`);
  return false;
}

/** Click "Continue on this browser" when Teams offers the app-or-browser choice. Missing is fine. */
export async function clickContinueOnThisBrowser(page: Page): Promise<void> {
  log("Step 2: Looking for 'Continue on this browser' button...");
  try {
    const continueButton = page.locator(teamsContinueButtonSelectors[0]).first();
    await continueButton.waitFor({ timeout: joinPolicy().teams.continueButtonTimeoutMs });
    await continueButton.click();
    log("✅ Clicked 'Continue on this browser' button");
    // Brief wait before pre-join readiness loop takes over
    await page.waitForTimeout(500);
  } catch (error) {
    log("ℹ️ Continue button not found, continuing...");
  }
}
