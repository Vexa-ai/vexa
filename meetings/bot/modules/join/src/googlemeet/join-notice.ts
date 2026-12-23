/**
 * A prompt Meet puts over the call before the bot is really in it: a notice that the meeting is being
 * recorded or transcribed, a notice that notes are being taken, or a question only a person may answer.
 *
 * The bot answers a notes notice the way every joiner does, with its «Join now», and never «Leave». A
 * recording notice it answers only when the launch says it may. Anything else is a real decision: the
 * bot holds and a person is asked.
 */
import { Locator, Page } from "playwright";
import { log } from "../_host";
import { BotConfig } from "../_host";
import { triggerEscalation, wasEscalationTriggered } from "../shared/escalation";
import {
  googleConsentPromptIndicators, googleNoticeDialogSelector, googleNoticeJoinNowSelector,
  googleNotesNoticeText, googleRecordingNoticeLabelSelector, googleRecordingNoticeText,
} from "./selectors";
import { AdmissionError } from "../shared/admission";

// The join notice on the page (selectors.ts), if any, and its "Join now". The one place that reads what a
// notice says: a dialog that names recording or transcription, and none of notes being taken, Gemini or
// sharing with a notetaker, is a `recording` notice, and while one is up no other notice is offered.
async function readMeetNotice(page: Page): Promise<{ kind: "recording" | "notes"; joinNow: Locator } | null> {
  try {
    const dialogs = page.locator(googleNoticeDialogSelector);
    const recording = dialogs.filter({ hasText: googleRecordingNoticeText, hasNotText: googleNotesNoticeText })
      .locator(googleNoticeJoinNowSelector).first();
    if (await recording.isVisible()) return { kind: "recording", joinNow: recording };
    // An icon or the dialog itself can say it only to a screen reader.
    const labelled = page.locator(googleRecordingNoticeLabelSelector).filter({ hasNotText: googleNotesNoticeText })
      .locator(googleNoticeJoinNowSelector).first();
    if (await labelled.isVisible()) return { kind: "recording", joinNow: labelled };
    // The locator is resolved again at the click: a dialog whose text turned into a recording notice in
    // between is not clicked.
    const notes = dialogs.filter({ hasText: googleNotesNoticeText }).locator(googleNoticeJoinNowSelector).first();
    if (await notes.isVisible()) return { kind: "notes", joinNow: notes };
  } catch {
    // An unreadable page shows no notice the bot could answer.
  }
  return null;
}

// Detect a Meet prompt over the call (a join notice, or Gemini's "take notes for me") — the bot isn't
// truly participating until it is answered (Vexa-ai/vexa#429, #1727). Mirrors
// checkForWaitingRoomIndicators: a pre-admission state that suppresses the "admitted" signal. Callers
// first try acknowledgeJoinNotice; only a prompt it can't answer escalates to needs_human_help.
export async function hasConsentPrompt(page: Page): Promise<boolean> {
  if (await readMeetNotice(page)) return true;
  for (const selector of googleConsentPromptIndicators) {
    try {
      const element = await page.locator(selector).first();
      if (await element.isVisible()) {
        return true;
      }
    } catch {
      continue;
    }
  }
  return false;
}

// Answer a Meet JOIN NOTICE by clicking the "Join now" inside it — exactly what a human joiner clicks.
// Never "Leave", which would drop the bot. Returns true when it clicked, false when there is no notice
// it may answer (the caller holds): one about recording or transcription only needs `acceptRecordingNotice`.
const NOTICE_CLICK_MS = 2_000;

export async function acknowledgeJoinNotice(page: Page, acceptRecordingNotice = false): Promise<boolean> {
  const notice = await readMeetNotice(page);
  if (!notice || (notice.kind === "recording" && !acceptRecordingNotice)) return false;
  try {
    // Wait until the button can be clicked, then read the notice again: while something covered it, the
    // dialog may have turned into one about recording.
    await notice.joinNow.click({ trial: true, timeout: NOTICE_CLICK_MS });
    const now = await readMeetNotice(page);
    if (now?.kind !== notice.kind) return false;
    await now.joinNow.click({ timeout: NOTICE_CLICK_MS });
    return true;
  } catch {
    return false;
  }
}

// A Meet prompt over the call or the lobby: a JOIN NOTICE is answered with its "Join now" and admission
// is re-checked on the next pass. Any other prompt is a consent decision the bot does not make: summon
// a human via needs_human_help and keep polling (mirrors the reCAPTCHA "stay for human solve" handling;
// #429 still holds there).
export async function answerMeetPrompt(page: Page, botConfig: BotConfig): Promise<void> {
  if (await acknowledgeJoinNotice(page, botConfig.acceptRecordingNotice)) {
    log('✅ Meet join notice — clicked "Join now"; re-checking admission');
    return;
  }
  if (wasEscalationTriggered() || !(await hasConsentPrompt(page))) return;
  log("🧑‍⚖️ Meet prompt the bot may not answer — escalating to needs_human_help; not auto-consenting.");
  await triggerEscalation(botConfig, "consent_required");
}

/** The reason code of a join that ended at Meet's recording or transcription notice. */
export const GOOGLE_RECORDING_NOTICE = "google_meet_recording_notice";

// The wait is over and Meet's recording or transcription notice is still up: the host did admit the bot,
// so this is not a lobby timeout, and another bot would stop at the same notice.
export async function throwIfRecordingNoticeUnanswered(page: Page): Promise<void> {
  if ((await readMeetNotice(page))?.kind !== "recording") return;
  throw new AdmissionError("denial",
    `${GOOGLE_RECORDING_NOTICE}: Google Meet is recording or transcribing this call and asks each participant to accept that before joining; ` +
    "nobody answered for the bot. Set VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE=1 to let bots accept it");
}
