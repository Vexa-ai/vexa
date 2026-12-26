/**
 * Set up the pre-join screen before "Join now": camera off, the bot's display name, computer
 * audio with the speaker on.
 *
 * Every step is best effort: a control Teams does not show is logged and skipped. The one check
 * that can stop a join, a "Join now" button that stays disabled, is join-now.ts.
 */
import { Page } from "playwright";
import { log, joinPolicy } from "../_host";
import {
  teamsCameraButtonSelectors, teamsNameInputSelectors, teamsComputerAudioRadioSelectors,
  teamsDontUseAudioRadioSelectors, teamsSpeakerEnableSelectors, teamsSpeakerDisableSelectors,
} from "./selectors";
import { teamsDisplayNameDisallowedChars } from "./prejoin-blocked";

/** Turn the camera off so the bot joins without video. */
export async function turnCameraOff(page: Page): Promise<void> {
  log("Step 3: Camera handling...");
  // Turn camera off to be unobtrusive
  try {
    const cameraButton = page.locator(teamsCameraButtonSelectors[0]);
    await cameraButton.waitFor({ timeout: 5000 });
    await cameraButton.click();
    log("✅ Camera turned off");
  } catch (error) {
    log("ℹ️ Camera button not found or already off");
  }
}

/** Type `botName` into the name input. Characters Teams' published rule refuses are logged as a hint; they decide nothing. */
export async function setDisplayName(page: Page, botName: string): Promise<void> {
  log("Step 4: Trying to set display name...");
  try {
    const nameInput = page.locator(teamsNameInputSelectors.join(', ')).first();
    await nameInput.waitFor({ timeout: joinPolicy().teams.nameInputTimeoutMs });
    await nameInput.fill(botName);
    log(`✅ Display name set to "${botName}"`);
    const disallowed = teamsDisplayNameDisallowedChars(botName);
    if (disallowed.length) {
      log(
        `⚠️ Display name contains characters Teams does not allow (${disallowed.join(" ")}); ` +
        `Teams accepts letters, numbers, spaces and - ' . _ @ — expect "Join now" to stay disabled`,
      );
    }
  } catch (error) {
    log("ℹ️ Display name input not found, continuing...");
  }
}

/** Select "Computer audio", turn the speaker on, and unmute the page's audio elements. */
export async function selectComputerAudio(page: Page): Promise<void> {
  log("Step 5: Ensuring Computer audio is selected...");
  try {
    const computerAudioRadio = page.locator(teamsComputerAudioRadioSelectors.join(', ')).first();
    const dontUseAudioRadio = page.locator(teamsDontUseAudioRadioSelectors.join(', ')).first();
    const computerAudioVisible = await computerAudioRadio.isVisible().catch(() => false);

    if (computerAudioVisible) {
      const dontUseAudioChecked =
        (await dontUseAudioRadio.isVisible().catch(() => false)) &&
        (await dontUseAudioRadio.getAttribute('aria-checked')) === 'true';

      if (dontUseAudioChecked) {
        log("⚠️ 'Don't use audio' detected. Switching to Computer audio...");
        await computerAudioRadio.click({ timeout: 5000 });
        await page.waitForTimeout(200);
      } else {
        await computerAudioRadio.click({ timeout: 5000 });
        await page.waitForTimeout(200);
      }
      log("✅ Computer audio selected.");
    } else {
      log("ℹ️ Audio radios not visible. Attempting to force-enable speaker...");
    }

    await enableSpeaker(page);
    await unmutePageAudio(page);
  } catch (error: any) {
    log(`ℹ️ Could not enforce Computer audio: ${error.message}. Continuing...`);
  }
}

/** Turn the speaker toggle on when it is off. */
async function enableSpeaker(page: Page): Promise<void> {
  const speakerOnButton = page.locator(teamsSpeakerEnableSelectors.join(', ')).first();
  const speakerOffButton = page.locator(teamsSpeakerDisableSelectors.join(', ')).first();

  const speakerOnVisible = await speakerOnButton.isVisible().catch(() => false);
  const speakerOffVisible = await speakerOffButton.isVisible().catch(() => false);

  if (speakerOnVisible) {
    await speakerOnButton.click({ timeout: 5000 });
    await page.waitForTimeout(100);
    log("✅ Speaker enabled via toggle.");
  } else if (speakerOffVisible) {
    log("ℹ️ Speaker already enabled.");
  } else {
    log("ℹ️ Speaker controls not visible; continuing with defaults.");
  }
}

/** In the page: unmute every audio element and start it playing. */
async function unmutePageAudio(page: Page): Promise<void> {
  await page.evaluate(() => {
    const audioEls = Array.from(document.querySelectorAll('audio'));
    audioEls.forEach((el: any) => {
      try {
        el.muted = false;
        el.autoplay = true;
        el.dataset.vexaTouched = 'true';
        if (typeof el.play === 'function') {
          el.play().catch(() => {});
        }
      } catch {}
    });
  });
}
