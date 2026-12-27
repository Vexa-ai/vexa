/**
 * After the knock: wait until the bot is in the call, or say exactly why it is not.
 *
 * Every poll reads the page in one fixed order, because Meet leaves old text behind when the state
 * changes: a refused page still shows a waiting-room button, and a denied one still shows lobby text.
 */
import { Page } from "playwright";
import { log, joinPolicy, callAwaitingAdmissionCallback, BotConfig } from "../_host";
import {
  checkEscalation, triggerEscalation, getEscalationExtensionMs, settleEscalationAtLobby,
} from "../shared/escalation";
import { AdmissionError } from "../shared/admission";
import { checkpoint } from "../shared/checkpoint";
import { throwIfGoogleJoinRefused, GoogleKnockExpiredError } from "./refusal";
import {
  checkForGoogleAdmissionIndicators, checkForWaitingRoomIndicators, checkForGoogleKnockExpired,
} from "./admission-signals";
import { answerMeetPrompt, throwIfRecordingNoticeUnanswered, hasConsentPrompt } from "./join-notice";
import { classifyGoogleRejection, REJECTION_MESSAGE } from "./rejection";

async function throwIfGoogleAdmissionRejected(page: Page, context: string): Promise<void> {
  const verdict = await classifyGoogleRejection(page);
  if (verdict.rejected) {
    log(`🚨 Bot admission concluded terminal for the Google Meet meeting (${verdict.reason}, ${context})`);
    throw new AdmissionError("denial", REJECTION_MESSAGE[verdict.reason!]);
  }
}

async function throwIfGoogleKnockExpired(page: Page, context: string): Promise<void> {
  const why = await checkForGoogleKnockExpired(page);
  if (why) {
    log(`⌛ Google Meet ended the join request unanswered (${why}, ${context})`);
    throw new GoogleKnockExpiredError(why);
  }
}

// Report the waiting room. A consent prompt over it still needs a human, so that request is repeated;
// any other request made before the waiting room showed is over.
async function reportWaitingRoom(page: Page, botConfig: BotConfig): Promise<void> {
  try {
    await callAwaitingAdmissionCallback(botConfig);
    log("Awaiting admission callback sent successfully");
    await settleEscalationAtLobby(botConfig, (await hasConsentPrompt(page)) ? "consent_required" : undefined);
  } catch (callbackError: any) {
    log(`Warning: Failed to send awaiting admission callback: ${callbackError.message}. Continuing with admission wait...`);
  }
}

/** How often the page is read while waiting. */
const pollMs = () => joinPolicy().google_meet.admissionPollMs;

/**
 * Wait up to `timeout` ms (plus any extension a call for human help granted) for the bot to be let
 * in. Tells the control plane once that the bot is awaiting admission. Returns true when admitted;
 * otherwise throws AdmissionError.
 */
export async function waitForGoogleMeetingAdmission(
  page: Page,
  timeout: number,
  botConfig: BotConfig
): Promise<boolean> {
  try {
    log("Waiting for Google Meet meeting admission...");

    // Take screenshot at start of admission check
    await checkpoint(page, "1-admission-start");

    // FIRST: Check if bot is already admitted (no waiting room needed)
    log("Checking if bot is already admitted to the Google Meet meeting...");

    // Check for any visible admission indicator (multiple selectors for robustness)
    // If meeting controls are visible, the bot is admitted — lobby indicators are unreliable
    const initialAdmissionFound = await checkForGoogleAdmissionIndicators(page, botConfig.acceptRecordingNotice);

    if (initialAdmissionFound) {
      log(`Found Google Meet admission indicator: visible meeting controls - Bot is already admitted to the meeting!`);

      // Take screenshot when already admitted
      await checkpoint(page, "2-admitted");

      // --- Call awaiting admission callback even for immediate admission ---
      try {
        await callAwaitingAdmissionCallback(botConfig);
        log("Awaiting admission callback sent successfully (immediate admission)");
      } catch (callbackError: any) {
        log(`Warning: Failed to send awaiting admission callback: ${callbackError.message}. Continuing...`);
      }

      log("Successfully admitted to the Google Meet meeting - no waiting room required");
      return true;
    }

    // Meet may refuse the knock outright ("You can't join this video call", see refusal.ts). Its
    // screen carries "Return to home screen", a waiting indicator, so this runs before that check.
    await throwIfGoogleJoinRefused(page, "admission start");

    log("Bot not yet admitted - checking for Google Meet waiting room indicators...");

    // Check for waiting room indicators using visibility checks
    let stillInWaitingRoom = false;
    let lobbySeen = false;

    const waitingRoomVisible = await checkForWaitingRoomIndicators(page);

    if (waitingRoomVisible) {
      log(`Found Google Meet waiting room indicator - Bot is still in waiting room`);

      // Take screenshot when waiting room indicator found
      await checkpoint(page, "4-waiting-room");

      // --- Call awaiting admission callback to notify meeting-api that bot is waiting ---
      await reportWaitingRoom(page, botConfig);

      stillInWaitingRoom = true;
      lobbySeen = true;
    }
    await answerMeetPrompt(page, botConfig);

    if (stillInWaitingRoom) {
      if (await waitInWaitingRoom(page, timeout, botConfig)) return true;
    } else {
      const startedAt = Date.now();
      const seen = await pollForAdmissionOrWaitingRoom(page, timeout, botConfig);
      if (seen === "admitted") return true;
      if (seen === "waiting") {
        lobbySeen = true;
        if (await waitInLateWaitingRoom(page, timeout, startedAt, botConfig)) return true;
      }
    }

    return await finalVerdict(page, botConfig, lobbySeen);
  } catch (error: any) {
    // Re-throw AdmissionError instances unchanged so callers can inspect outcome.
    if (error instanceof AdmissionError) throw error;
    throw new AdmissionError("join_failure",
      `Bot was not admitted into the Google Meet meeting within the timeout period: ${error.message}`
    );
  }
}

/**
 * The bot is in the waiting room: read the page until it is let in or the time runs out. True when it
 * is in, false when the time ran out with the waiting room gone; still waiting at the end throws
 * lobby_timeout.
 */
async function waitInWaitingRoom(
  page: Page,
  timeout: number,
  botConfig: BotConfig
): Promise<boolean> {
  log(`Bot is in Google Meet waiting room. Waiting for ${timeout}ms for admission...`);

  const startTime = Date.now();
  let unknownStateDuration = 0;
  const effectiveTimeout = () => timeout + getEscalationExtensionMs();

  while (Date.now() - startTime < effectiveTimeout()) {
    // Host denial can leave stale waiting-room text in the DOM. Check the
    // terminal rejection state before treating the page as still waiting.
    await throwIfGoogleJoinRefused(page, "waiting-room polling");
    await throwIfGoogleAdmissionRejected(page, "waiting-room polling");
    await throwIfGoogleKnockExpired(page, "waiting-room polling");

    // Check if we're still in waiting room using visibility
    const stillWaiting = await checkForWaitingRoomIndicators(page);

    if (!stillWaiting) {
      log("Google Meet waiting room indicator disappeared - checking if bot was admitted or rejected...");
      unknownStateDuration += pollMs();

      // Check for admission indicators since waiting room disappeared and no rejection found
      const admissionFound = await checkForGoogleAdmissionIndicators(page, botConfig.acceptRecordingNotice);

      if (admissionFound) {
        log(`✅ Bot was admitted to the Google Meet meeting: meeting controls confirmed`);
        return true;
      }

      // Keep waiting if neither admitted nor rejected
    } else {
      unknownStateDuration = 0;
    }
    // The lobby text can stay rendered behind a Meet prompt, or be gone.
    await answerMeetPrompt(page, botConfig);

    // Escalation check
    const elapsedMs = Date.now() - startTime;
    const escalation = checkEscalation(elapsedMs, timeout, unknownStateDuration);
    if (escalation) {
      await triggerEscalation(botConfig, escalation.reason);
    }

    // Wait before next check
    await page.waitForTimeout(pollMs());
    log(`Still in Google Meet waiting room... ${Math.round((Date.now() - startTime) / 1000)}s elapsed`);
  }

  // After waiting, check if we're still in waiting room using visibility
  const finalWaitingCheck = await checkForWaitingRoomIndicators(page);

  if (finalWaitingCheck) {
    await throwIfRecordingNoticeUnanswered(page);
    throw new AdmissionError("lobby_timeout", "Bot is still in the Google Meet waiting room after timeout - not admitted to the meeting");
  }
  return false;
}

/** Neither the call nor the waiting room is on screen yet: read the page until one of them is, or the time runs out. */
async function pollForAdmissionOrWaitingRoom(
  page: Page,
  timeout: number,
  botConfig: BotConfig
): Promise<"admitted" | "waiting" | "neither"> {
  log(`No waiting room detected. Polling for admission for up to ${timeout}ms...`);
  const startTime = Date.now();
  let unknownStateDuration = 0;
  const effectiveTimeout = () => timeout + getEscalationExtensionMs();
  while (Date.now() - startTime < effectiveTimeout()) {
    // The hook's `blocked` state is known to the host, but nothing emits it yet.
    // hasRecaptchaChallenge() detects a VISIBLE, challenge-sized widget, which is the
    // narrow half of the signal; the blank block page half needs a run that actually
    // reproduces a block (datacenter egress arm) before it can drive `blocked` without
    // false positives.

    // Refusal and rejection checks first
    await throwIfGoogleJoinRefused(page, "polling mode");
    await throwIfGoogleAdmissionRejected(page, "polling mode");
    await throwIfGoogleKnockExpired(page, "polling mode");

    // Admission indicators — if meeting controls are visible, bot is admitted
    // regardless of any residual lobby-like elements in the DOM
    const admissionFound = await checkForGoogleAdmissionIndicators(page, botConfig.acceptRecordingNotice);
    if (admissionFound) {
      log("✅ Bot admitted during polling window (meeting controls visible)");
      return "admitted";
    }

    // If lobby appears later, switch to waiting-room handling by breaking
    const lobbyVisible = await checkForWaitingRoomIndicators(page);
    if (lobbyVisible) {
      log("ℹ️ Waiting room appeared during polling. Switching to waiting-room monitoring...");

      // --- Call awaiting admission callback when waiting room appears during polling ---
      await reportWaitingRoom(page, botConfig);

      return "waiting";
    }

    // A prompt can come up here with no lobby text at all.
    await answerMeetPrompt(page, botConfig);

    // Track unknown state for escalation
    unknownStateDuration += pollMs();
    const elapsedMs = Date.now() - startTime;
    const escalation = checkEscalation(elapsedMs, timeout, unknownStateDuration);
    if (escalation) {
      await triggerEscalation(botConfig, escalation.reason);
    }

    await page.waitForTimeout(pollMs());
    log(`Polling for Google Meet admission... ${Math.round((Date.now() - startTime) / 1000)}s elapsed`);
  }
  return "neither";
}

/** The waiting room that showed up during the poll: it gets what is left of `timeout`, counted from
 *  `startedAt`, the start of that poll. True when the bot is let in. */
async function waitInLateWaitingRoom(
  page: Page,
  timeout: number,
  startedAt: number,
  botConfig: BotConfig
): Promise<boolean> {
  while (Date.now() - startedAt < timeout + getEscalationExtensionMs()) {
    await throwIfGoogleJoinRefused(page, "late waiting-room polling");
    await throwIfGoogleAdmissionRejected(page, "late waiting-room polling");
    await throwIfGoogleKnockExpired(page, "late waiting-room polling");

    const stillWaiting = await checkForWaitingRoomIndicators(page);
    if (!stillWaiting) {
      const admissionFound = await checkForGoogleAdmissionIndicators(page, botConfig.acceptRecordingNotice);
      if (admissionFound) return true;
    }
    await answerMeetPrompt(page, botConfig);
    const escalation = checkEscalation(Date.now() - startedAt, timeout, 0);
    if (escalation) await triggerEscalation(botConfig, escalation.reason);
    await page.waitForTimeout(pollMs());
  }
  return false;
}

/**
 * The time ran out: one last read of the page decides between admitted, turned away, still waiting and
 * never there. A lobby seen earlier (`lobbySeen`) and missing at this last look is still a request
 * nobody answered: Meet's lobby text comes and goes while the bot waits.
 */
async function finalVerdict(page: Page, botConfig: BotConfig, lobbySeen: boolean): Promise<boolean> {
  // Final check after waiting/polling
  log("Performing final admission check after waiting/polling window...");
  const finalAdmissionFound = await checkForGoogleAdmissionIndicators(page, botConfig.acceptRecordingNotice);
  const finalLobbyVisible = await checkForWaitingRoomIndicators(page);
  if (finalAdmissionFound && !finalLobbyVisible) {
    await checkpoint(page, "2-admitted");
    log("Successfully admitted to the Google Meet meeting");
    return true;
  }

  // Before concluding failure, check for rejection one last time
  log("No admission indicators after timeout - checking rejection one last time...");
  await throwIfGoogleJoinRefused(page, "final check");
  await throwIfGoogleAdmissionRejected(page, "final check");
  await throwIfGoogleKnockExpired(page, "final check");

  // Distinguish lobby-timeout from join-failure by checking waiting-room state
  const lobbyStillVisible = await checkForWaitingRoomIndicators(page);
  await checkpoint(page, "3-no-indicators");
  await throwIfRecordingNoticeUnanswered(page);
  if (lobbyStillVisible) {
    throw new AdmissionError("lobby_timeout", "Bot is still in the Google Meet waiting room after timeout — host did not admit");
  }
  if (lobbySeen) {
    throw new AdmissionError("lobby_timeout", "Bot asked to join the Google Meet meeting and was in its waiting room, and nobody admitted it before the timeout");
  }
  throw new AdmissionError("join_failure", "Bot failed to join the Google Meet meeting — no meeting indicators found within timeout");
}
