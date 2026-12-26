/**
 * A prompt Meet puts over the call before the bot is really in it: a notice that the meeting is being
 * recorded or transcribed, a notice that notes are being taken, or a question only a person may answer.
 *
 * The bot answers a notes notice the way every joiner does, with its «Join now», and never «Leave». A
 * recording notice it answers only when the launch says it may. Anything else is a real decision: the
 * bot holds and a person is asked. When both notices are up at once, the bot answers the notes notice,
 * leaves the recording notice as it is, and joins.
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

interface MeetNotices {
  /** "Join now" of a notice about notes being taken, Gemini or sharing with a notetaker. */
  notes: Locator | null;
  /** "Join now" of a notice that names recording or transcription and none of those. */
  recording: Locator | null;
}

// The recording notice that stood beside a notes notice when the bot answered that one, by page. It no
// longer holds the bot. Forgotten once no recording notice is up, so one that comes later holds again.
const leftBesideNotes = new WeakSet<Page>();

// The join notices on the page (selectors.ts). The one place that reads what a notice says.
async function readMeetNotices(page: Page): Promise<MeetNotices> {
  const up: MeetNotices = { notes: null, recording: null };
  try {
    const dialogs = page.locator(googleNoticeDialogSelector);
    // Each locator is resolved again at the click: a dialog whose text changed kind in between is not clicked.
    const notes = dialogs.filter({ hasText: googleNotesNoticeText }).locator(googleNoticeJoinNowSelector).first();
    const recording = dialogs.filter({ hasText: googleRecordingNoticeText, hasNotText: googleNotesNoticeText })
      .locator(googleNoticeJoinNowSelector).first();
    // An icon or the dialog itself can say it only to a screen reader.
    const labelled = page.locator(googleRecordingNoticeLabelSelector).filter({ hasNotText: googleNotesNoticeText })
      .locator(googleNoticeJoinNowSelector).first();
    if (await recording.isVisible()) up.recording = recording;
    else if (await labelled.isVisible()) up.recording = labelled;
    else leftBesideNotes.delete(page);
    if (await notes.isVisible()) up.notes = notes;
  } catch {
    // An unreadable page shows no further notice the bot could answer.
  }
  return up;
}

/** Whether a recording notice is up that still waits for an answer. */
function recordingHolds(page: Page, up: MeetNotices): boolean {
  return !!up.recording && !leftBesideNotes.has(page);
}

// Detect a Meet prompt over the call (a join notice, or Gemini's "take notes for me") — the bot isn't
// truly participating until it is answered (Vexa-ai/vexa#429, #1727). Mirrors
// checkForWaitingRoomIndicators: a pre-admission state that suppresses the "admitted" signal. Callers
// first try acknowledgeJoinNotice; only a prompt it can't answer escalates to needs_human_help.
export async function hasConsentPrompt(page: Page): Promise<boolean> {
  const up = await readMeetNotices(page);
  if (up.notes || recordingHolds(page, up)) return true;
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
  const pick = (up: MeetNotices): keyof MeetNotices | null =>
    up.recording && acceptRecordingNotice ? "recording" : up.notes ? "notes" : null;
  const before = await readMeetNotices(page);
  const kind = pick(before);
  if (!kind) return false;
  try {
    // Wait until the button can be clicked, then read the notices again: while something covered it, the
    // dialog may have turned into one about recording.
    await before[kind]!.click({ trial: true, timeout: NOTICE_CLICK_MS });
    const now = await readMeetNotices(page);
    if (pick(now) !== kind) return false;
    await now[kind]!.click({ timeout: NOTICE_CLICK_MS });
    if (kind === "notes" && now.recording) {
      leftBesideNotes.add(page);
      log("Meet recording notice beside the notes notice: left unanswered");
    }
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
  if (!recordingHolds(page, await readMeetNotices(page))) return;
  throw new AdmissionError("denial",
    `${GOOGLE_RECORDING_NOTICE}: Google Meet is recording or transcribing this call and asks each participant to accept that before joining; ` +
    "nobody answered for the bot. Set VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE=1 to let bots accept it");
}
