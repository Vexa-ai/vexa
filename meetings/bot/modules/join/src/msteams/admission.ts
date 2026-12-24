/**
 * Decides whether the bot was let into the meeting after "Join now": already in, waiting in the
 * lobby, denied by the host, or timed out.
 *
 * A denial and a lobby timeout are AdmissionError, thrown unchanged so the bot can tell a
 * host's "no" from a fault. Everything else that goes wrong is a plain Error, which the bot
 * treats as a failed join.
 */
import { Page } from "playwright";
import { type BotConfig, log, joinPolicy, callAwaitingAdmissionCallback } from "../_host";
import { AdmissionError } from "../shared/admission";
import { getEscalationExtensionMs, checkEscalation, triggerEscalation } from "../shared/escalation";
import { throwIfTeamsAnonymousRefused } from "./anonymous-refusal";
import { clearAvConfirmModalAndRejoin, isTeamsAvConfirmModalVisible } from "./modals";
import {
  checkForAdmissionIndicators, isLobbyTextVisible, isJoinNowVisible, checkForTeamsRejection,
} from "./admission-signals";

/** How often the page is read while waiting. */
const admissionPollMs = () => joinPolicy().teams.admissionPollMs;
/** Pause before "awaiting admission" is reported, so the host has processed "joining" first. */
const AWAITING_ADMISSION_DELAY_MS = 1000;

/**
 * Wait up to `timeout` ms (plus any extension a help request granted) for the bot to be let in.
 * Returns true when it is in the meeting.
 *
 * Reports "awaiting admission" to the host only when the bot is really waiting; a bot let in at
 * once goes from joining straight to admitted.
 */
export async function waitForTeamsMeetingAdmission(
  page: Page,
  timeout: number,
  botConfig: BotConfig
): Promise<boolean> {
  try {
    log("Waiting for Teams meeting admission...");
    throwIfTeamsAnonymousRefused(page);

    // The audio/video dialog can still be up here: it blocks the join and keeps "Join now" on screen,
    // which would read as a waiting room.
    await clearAvConfirmModalAndRejoin(page);

    log("Checking if bot is already admitted to the Teams meeting...");
    if (await isInMeeting(page)) {
      log("Successfully admitted to the Teams meeting - no waiting room required");
      return true;
    }

    log("Bot not yet admitted - checking for Teams waiting room indicators...");
    if (await isWaiting(page)) {
      log(`Found Teams waiting room indicator: lobby text or Join now button visible - Bot is still in waiting room`);
      await reportAwaitingAdmission(botConfig, AWAITING_ADMISSION_DELAY_MS);
      if (await waitInLobby(page, timeout, botConfig)) return true;
    }

    log("Checking for Teams meeting controls as primary admission indicator...");
    if (await isInMeeting(page)) {
      log("Successfully admitted to the Teams meeting");
      return true;
    }
    return await pollForTransition(page, timeout, botConfig);
  } catch (error: any) {
    // A typed verdict passes unchanged: the driver reads its outcome.
    if (error instanceof AdmissionError) throw error;
    throw new Error(
      `Bot was not admitted into the Teams meeting within the timeout period: ${error.message}`
    );
  }
}

/** Throws what the page shows: the host's refusal as a denial, Teams' own failed join as a join failure. */
async function throwIfRefused(page: Page): Promise<void> {
  const refused = await checkForTeamsRejection(page);
  if (refused === "denial") {
    log("🚨 Bot was rejected from the Teams meeting by admin");
    throw new AdmissionError("denial", "Bot admission was rejected by meeting admin");
  }
  if (refused === "join_failure") {
    log("Teams says the join failed");
    throw new AdmissionError("join_failure", "teams_join_failed: Teams showed that the join failed");
  }
}

/** In the meeting: a usable Leave button, and neither the lobby text nor "Join now" on screen. */
async function isInMeeting(page: Page): Promise<boolean> {
  const leaveButton = await checkForAdmissionIndicators(page);
  const lobbyText = await isLobbyTextVisible(page);
  const joinNow = await isJoinNowVisible(page);
  return leaveButton && !lobbyText && !joinNow;
}

/** Waiting: the lobby text or the pre-join "Join now" button is on screen. */
async function isWaiting(page: Page): Promise<boolean> {
  const lobbyText = await isLobbyTextVisible(page);
  const joinNow = await isJoinNowVisible(page);
  return lobbyText || joinNow;
}

/**
 * Tell the host the bot is waiting to be let in, after `delayMs`. A host that cannot be told is
 * logged and the wait goes on.
 */
async function reportAwaitingAdmission(botConfig: BotConfig, delayMs: number): Promise<void> {
  if (delayMs > 0) await new Promise(resolve => setTimeout(resolve, delayMs));
  try {
    await callAwaitingAdmissionCallback(botConfig);
    log("Awaiting admission callback sent successfully");
  } catch (callbackError: any) {
    log(`Warning: Failed to send awaiting admission callback: ${callbackError.message}. Continuing with admission wait...`);
  }
}

/**
 * Stay in the lobby until the bot is in or the time runs out. True when the bot is in (a usable Leave
 * button); false when the time ran out with the waiting signs gone but no Leave button. A page that
 * shows neither for over 10 s asks for help, and one that shows neither for join_policy
 * transitionTimeoutMs fails the join: that state does not get the lobby's budget. Throws the denial
 * when the host said no, and the lobby timeout when the bot is still waiting at the end.
 */
async function waitInLobby(page: Page, timeout: number, botConfig: BotConfig): Promise<boolean> {
  log(`Bot is in Teams waiting room. Waiting for ${timeout}ms for admission...`);

  const startTime = Date.now();
  let unknownStateDuration = 0;
  const effectiveTimeout = () => timeout + getEscalationExtensionMs();

  while (Date.now() - startTime < effectiveTimeout()) {
    throwIfTeamsAnonymousRefused(page);
    // If the only reason we look "stuck in waiting room" is the AV-confirm
    // modal pinning the pre-join "Join now" button, clear it and re-join.
    if (await isTeamsAvConfirmModalVisible(page)) {
      log("ℹ️ AV-confirmation modal detected during admission wait — clearing it");
      await clearAvConfirmModalAndRejoin(page);
      await page.waitForTimeout(500);
    }

    const stillWaiting = await isWaiting(page);

    if (!stillWaiting) {
      log("Teams waiting room indicator disappeared - checking if bot was admitted or rejected...");
      unknownStateDuration += admissionPollMs();

      // CRITICAL: Check for rejection first since that's a definitive outcome
      await throwIfRefused(page);

      // Check for admission indicators since waiting room disappeared and no rejection found
      const leaveButtonNowFound = await checkForAdmissionIndicators(page);

      if (leaveButtonNowFound) {
        log(`✅ Bot was admitted to the Teams meeting: Leave button confirmed`);
        return true;
      }
      // Neither in nor waiting: past 10 s of this the bot asks for help, and it waits only as long as a transition may take.
      if (unknownStateDuration >= joinPolicy().teams.transitionTimeoutMs) {
        throw new Error("Bot failed to join the Teams meeting - no meeting indicators found after the waiting room went away");
      }
      log("⚠️ Teams waiting room disappeared but no admission indicator found yet - still waiting");
    } else {
      unknownStateDuration = 0;
    }

    // Escalation check
    const elapsedMs = Date.now() - startTime;
    const escalation = checkEscalation(elapsedMs, timeout, unknownStateDuration);
    if (escalation) {
      await triggerEscalation(botConfig, escalation.reason);
    }

    // Wait before next check
    await page.waitForTimeout(admissionPollMs());
    log(`Still in Teams waiting room... ${Math.round((Date.now() - startTime) / 1000)}s elapsed`);
  }

  if (await isWaiting(page)) {
    throw new AdmissionError("lobby_timeout", "Bot is still in the Teams waiting room after timeout - not admitted to the meeting");
  }
  return false;
}

/**
 * The page shows neither meeting nor lobby yet. Read it every join_policy admissionPollMs for up to
 * transitionTimeoutMs: a denial throws, a Leave button means in, the lobby text starts a lobby wait
 * of `timeout`. Nothing by the end is a failed join.
 */
async function pollForTransition(page: Page, timeout: number, botConfig: BotConfig): Promise<boolean> {
  // The bot may still be transitioning. Poll for admission indicators
  // before concluding failure.
  const { transitionTimeoutMs } = joinPolicy().teams;
  log(`No Teams meeting indicators found yet — polling for up to ${Math.round(transitionTimeoutMs / 1000)}s...`);
  const pollStart = Date.now();

  while (Date.now() - pollStart < transitionTimeoutMs) {
    await page.waitForTimeout(admissionPollMs());
    throwIfTeamsAnonymousRefused(page);

    // Check for rejection first
    await throwIfRefused(page);

    // Check for admission
    const leaveButtonFound = await checkForAdmissionIndicators(page);
    if (leaveButtonFound) {
      log("✅ Bot admitted during polling (Leave button found)");
      return true;
    }

    // Check for waiting room (enter the waiting loop)
    const lobbyText = await isLobbyTextVisible(page).catch(() => false);
    if (lobbyText) {
      log("Found Teams lobby text — entering waiting room loop...");
      await reportAwaitingAdmission(botConfig, 0);
      return await waitInLateLobby(page, timeout);
    }

    log(`Polling for admission... ${Math.round((Date.now() - pollStart) / 1000)}s elapsed`);
  }

  // After polling timeout, final check
  log("Polling timeout reached — final admission check...");
  const finalCheck = await checkForAdmissionIndicators(page);
  if (finalCheck) {
    log("✅ Bot admitted after polling timeout (Leave button found)");
    return true;
  }

  log("No admission, rejection, or lobby indicators found after polling — bot failed to join");
  throw new Error("Bot failed to join the Teams meeting - no meeting indicators found after polling");
}

/** The lobby that showed up during the poll. Here only a Leave button counts as in. */
async function waitInLateLobby(page: Page, timeout: number): Promise<boolean> {
  const lobbyStart = Date.now();
  while (Date.now() - lobbyStart < timeout) {
    throwIfTeamsAnonymousRefused(page);
    if (await isTeamsAvConfirmModalVisible(page)) {
      await clearAvConfirmModalAndRejoin(page);
      await page.waitForTimeout(500);
    }
    const stillInLobby = await isLobbyTextVisible(page).catch(() => false);
    if (!stillInLobby) {
      const admittedNow = await checkForAdmissionIndicators(page);
      if (admittedNow) {
        log("✅ Bot was admitted from the lobby!");
        return true;
      }
      await throwIfRefused(page);
    }
    await page.waitForTimeout(admissionPollMs());
    log(`Still in Teams waiting room... ${Math.round((Date.now() - lobbyStart) / 1000)}s elapsed`);
  }
  throw new AdmissionError("lobby_timeout", "Bot is still in the Teams waiting room after timeout");
}
