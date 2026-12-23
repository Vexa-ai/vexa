import { Locator, Page } from "playwright";
import { log, callAwaitingAdmissionCallback, callBlockedCallback } from "../_host";
import { BotConfig } from "../_host";
import { checkEscalation, triggerEscalation, getEscalationExtensionMs, settleEscalationAtLobby, wasEscalationTriggered } from "../shared/escalation";
import {
  googleInitialAdmissionIndicators,
  googleWaitingRoomIndicators,
  googleRejectionIndicators,
  googleConsentPromptIndicators,
  googleNoticeDialogSelector,
  googleNoticeJoinNowSelector,
  googleNotesNoticeText,
  googleRecordingNoticeText,
  googleKnockExpiredIndicators
} from "./selectors";

// AdmissionError + AdmissionOutcome moved to ../shared/admission so every platform (jitsi/zoom/
// teams) throws the SAME typed error the JoinDriver maps, without one platform depending on another.
import { AdmissionError } from "../shared/admission";
import { redactMeetingUrl } from "../shared/url-redaction";
import { throwIfGoogleJoinRefused, checkForGoogleJoinRefused, GoogleKnockExpiredError } from "./refusal";

// A LIVE reCAPTCHA challenge is a VISIBLE, challenge-sized `iframe[src*="recaptcha"]` —
// the "I'm not a robot" anchor or the opened bframe. Frame-URL presence is NOT a
// challenge: Google Meet loads reCAPTCHA Enterprise INVISIBLY on every normal join (a
// background bot-scoring frame whose iframe is display:none), so a `/recaptcha/` frame
// exists on clean joins and on host-denial screens alike. A live challenge keeps the bot
// ON the page (instead of quitting) so it can be solved by a human over VNC or an agent
// over CDP — after which the normal admission poll proceeds into the meeting.
const CAPTCHA_MIN_WIDTH = 120;
const CAPTCHA_MIN_HEIGHT = 40;
export async function hasRecaptchaChallenge(page: Page): Promise<boolean> {
  try {
    const frames = page.frames().filter(f => (f.url() || "").includes("/recaptcha/"));
    if (frames.length === 0) return false;
    const iframes = page.locator('iframe[src*="recaptcha"]');
    const count = await iframes.count().catch(() => 0);
    for (let i = 0; i < count; i++) {
      const el = iframes.nth(i);
      if (!(await el.isVisible().catch(() => false))) continue;
      // Size guard: a scoring/telemetry stub can be a 1x1 or 0x0 visible node; a real
      // challenge widget is at least checkbox-sized. Unmeasurable box → keep the
      // conservative "stay for solve" reading (the stay is now bounded, see below).
      const box = typeof (el as any).boundingBox === "function"
        ? await (el as any).boundingBox().catch(() => null)
        : null;
      if (!box) return true;
      if (box.width >= CAPTCHA_MIN_WIDTH && box.height >= CAPTCHA_MIN_HEIGHT) return true;
    }
    return false;
  } catch {
    return false;
  }
}

// EXPLICIT host-denial copy. `googleRejectionIndicators` mixes two very different things:
// unambiguous "the host said no" text, and generic error affordances ("Try again",
// "Go back", "Access denied") that also render on Google's bot-block / invalid-state
// pages. Only the second kind may ever be re-read as bot-detection; an explicit denial is
// the host's answer and no captcha on the page can overturn it.
const EXPLICIT_HOST_DENIAL_COPY = [
  "denied your request",
  "request to join was denied",
  "you were denied",
  "weren't allowed to join",
  "weren’t allowed to join",
  "not allowed to join",
  "not admitted",
  "ask to join again",
];
export function isExplicitDenialIndicator(selector: string): boolean {
  const s = (selector || "").toLowerCase();
  return EXPLICIT_HOST_DENIAL_COPY.some(copy => s.includes(copy));
}

// Bound on the stay-for-solve path. Suppressing a rejection indicator because a captcha
// is on screen is a WAGER that a human/agent will solve it; the wager must expire, or the
// bot polls until the admission timeout and the meeting never reaches a terminal state.
export const CAPTCHA_SOLVE_GRACE_MS = 120_000;
// First moment we suppressed a rejection indicator for this page. Per-page (WeakMap) so a
// bot's pages never share the clock and nothing leaks after the page is gone.
const captchaSuppressionSince = new WeakMap<object, number>();

export type GoogleRejectionReason = "host_denial" | "error_page" | "captcha_unsolved";
export type GoogleRejectionVerdict = {
  rejected: boolean;
  reason: GoogleRejectionReason | null;
  selector: string | null;
};

/**
 * Classify the page into a rejection verdict. The discrimination rule, in order:
 *
 *  1. EXPLICIT host-denial copy visible → REJECTED (`host_denial`), whatever else is on
 *     the page. A reCAPTCHA element cannot overturn a host's "no" (#840).
 *  2. Ambiguous error affordance + LIVE captcha challenge → not rejected, stay for solve,
 *     but only within CAPTCHA_SOLVE_GRACE_MS of the first suppression.
 *  3. Grace expired → REJECTED (`captcha_unsolved`): terminal beats hanging.
 *  4. Ambiguous error affordance, no live challenge → REJECTED (`error_page`) — the
 *     pre-existing #444 conflation, unchanged by this fix.
 */
export async function classifyGoogleRejection(
  page: Page,
  now: number = Date.now(),
): Promise<GoogleRejectionVerdict> {
  const isVisible = async (selector: string): Promise<boolean> => {
    try {
      return await (await page.locator(selector).first()).isVisible();
    } catch {
      return false;
    }
  };
  try {
    // PASS 1 — explicit host denials, scanned BEFORE anything ambiguous so the verdict
    // does not depend on the order of googleRejectionIndicators.
    for (const selector of googleRejectionIndicators) {
      if (!isExplicitDenialIndicator(selector)) continue;
      if (!(await isVisible(selector))) continue;
      captchaSuppressionSince.delete(page as unknown as object);
      log(`🚨 Google Meet admission rejection detected: explicit host denial "${selector}" (wins over any reCAPTCHA element on the page)`);
      return { rejected: true, reason: "host_denial", selector };
    }

    // PASS 2 — ambiguous error affordances; these, and only these, may be re-read as
    // bot-detection while a live challenge is on screen.
    for (const selector of googleRejectionIndicators) {
      if (isExplicitDenialIndicator(selector)) continue;
      try {
        if (!(await isVisible(selector))) continue;

        if (await hasRecaptchaChallenge(page)) {
          const since = captchaSuppressionSince.get(page as unknown as object) ?? now;
          captchaSuppressionSince.set(page as unknown as object, since);
          const waited = now - since;
          if (waited < CAPTCHA_SOLVE_GRACE_MS) {
            log(`🤖 Live reCAPTCHA challenge alongside ambiguous indicator "${selector}" — treating as bot-detection, NOT admin rejection. Staying for manual/agent solve (${Math.round(waited / 1000)}s/${Math.round(CAPTCHA_SOLVE_GRACE_MS / 1000)}s).`);
            return { rejected: false, reason: null, selector };
          }
          captchaSuppressionSince.delete(page as unknown as object);
          log(`⏱️ reCAPTCHA stay-for-solve bound exceeded (${Math.round(waited / 1000)}s > ${Math.round(CAPTCHA_SOLVE_GRACE_MS / 1000)}s) with "${selector}" still on screen — concluding terminal instead of polling forever.`);
          return { rejected: true, reason: "captcha_unsolved", selector };
        }

        captchaSuppressionSince.delete(page as unknown as object);
        log(`🚨 Google Meet admission rejection detected: Found rejection indicator "${selector}"`);
        return { rejected: true, reason: "error_page", selector };
      } catch (e) {
        // Continue checking other selectors
        continue;
      }
    }
    captchaSuppressionSince.delete(page as unknown as object);
    return { rejected: false, reason: null, selector: null };
  } catch (error: any) {
    log(`Error checking for Google Meet rejection: ${error.message}`);
    return { rejected: false, reason: null, selector: null };
  }
}

// Function to check if bot has been rejected from the meeting
export async function checkForGoogleRejection(page: Page, now: number = Date.now()): Promise<boolean> {
  return (await classifyGoogleRejection(page, now)).rejected;
}

// Helper function to check for any visible and enabled admission indicators
/**
 * Diagnostic: dump the exact DOM truth the admission oracle keys on, so a live
 * run can be cross-checked against the host participant list (no false pos/neg).
 * Gated on DEBUG_ADMISSION so it never runs in production.
 */
/**
 * Count REAL participant tiles, excluding the self "Backgrounds and effects" panel.
 *
 * Google Meet gives the local effects/self-preview element a `data-participant-id`
 * too (its label leads with the "visual_effects" icon ligature / "Backgrounds and
 * effects"), so it is present in BOTH the lobby and the call. Raw `[data-participant-id]`
 * count is therefore >=1 even in the lobby (verified live 2026-06-12 vs host ground
 * truth) — making admission depend entirely on the waiting-room negative guard.
 * A REAL participant tile (self once in-call, or any remote) has a human-name label.
 * Presence of >=1 such tile is a POSITIVE admitted signal independent of that guard.
 */
const EFFECTS_TILE = /visual_effects|backgrounds and effects/i;
export async function countRealParticipantTiles(page: Page): Promise<number> {
  try {
    const labels = await page.locator("[data-participant-id]").evaluateAll(
      els => els.map(e => e.getAttribute("aria-label") || (e.textContent || "").trim()),
    );
    return labels.filter(l => l && !EFFECTS_TILE.test(l)).length;
  } catch {
    return 0;
  }
}

export async function dumpAdmissionState(page: Page, tag: string): Promise<void> {
  if (!process.env.DEBUG_ADMISSION) return;
  try {
    const url = redactMeetingUrl(page.url());
    const wr = await checkForWaitingRoomIndicators(page).catch(() => null);
    const pid = await page.locator("[data-participant-id]").evaluateAll(
      els => els.map(e => ({ id: e.getAttribute("data-participant-id"), label: e.getAttribute("aria-label") || (e.textContent || "").trim().slice(0, 30) })),
    ).catch(() => []);
    const self = await page.locator("[data-self-name]").evaluateAll(
      els => els.map(e => e.getAttribute("data-self-name") || ""),
    ).catch(() => []);
    const recaptchaFrames = page.frames().filter(f => (f.url() || "").includes("/recaptcha/")).length;
    const realTiles = await countRealParticipantTiles(page);
    log(`🔎 [ADMIT-DUMP ${tag}] url=${url} waitingRoom=${wr} realTiles=${realTiles} participantTiles=${pid.length} ${JSON.stringify(pid)} selfName=${self.length}${self.length ? " " + JSON.stringify(self) : ""} recaptchaFrames=${recaptchaFrames}`);
  } catch (e: any) {
    log(`🔎 [ADMIT-DUMP ${tag}] dump error: ${e?.message}`);
  }
}

export async function checkForGoogleAdmissionIndicators(page: Page, acceptRecordingNotice = false): Promise<boolean> {
  await dumpAdmissionState(page, "check");
  // 0. A JOIN NOTICE over the call ("Gemini is taking notes", "…will be shared with <notetaker>",
  // Leave / Join now) is answered with "Join now", as any participant does (these notices are the one
  // exception to #429). Before the waiting-room guard: Meet keeps the lobby text rendered behind the
  // notice, so that guard stays true until the notice is answered.
  const noticeAnswered = await acknowledgeJoinNotice(page, acceptRecordingNotice);
  if (noticeAnswered) log(`✅ Meet join notice — clicked "Join now" to enter the meeting`);

  // 1. NEGATIVE GUARD: If any waiting room indicator is visible,
  // the bot is NOT admitted — lobby toolbar buttons are false positives.
  const inWaitingRoom = await checkForWaitingRoomIndicators(page);
  if (inWaitingRoom) {
    log(`⚠️ Waiting room indicator visible — suppressing admission (lobby buttons are false positives)`);
    return false;
  }

  // 1b. Any other Meet prompt over the call. Meeting controls can be visible behind it, but the bot
  // is not truly participating until a human answers it — reporting admitted here yields "status
  // active, 0 transcriptions" (Vexa-ai/vexa#429, #1727).
  if (!noticeAnswered && await hasConsentPrompt(page)) {
    log(`⚠️ Meet prompt the bot may not answer — suppressing admission (bot not truly in the call)`);
    return false;
  }

  // Wake the UI before probing. Google Meet auto-hides the in-call toolbar
  // (mic/camera/present/leave) after a few seconds of no pointer activity — and the
  // bot never moves a real mouse. Once admitted (especially when a participant is
  // *presenting*, which restyles the chrome), every toolbar selector reads
  // isVisible:false, so the bot wrongly concludes "not admitted", keeps polling, and
  // false-escalates to unknown_blocking_state / needs_human_help while actually sitting
  // in the call (observed live: meeting in-progress, "X (Presenting)" visible, 0
  // transcripts). A synthetic pointer move re-reveals the toolbar so isVisible() is
  // meaningful again. Best-effort; ignore failures.
  try {
    await page.mouse.move(640, 360);
    await page.mouse.move(960, 540);
  } catch { /* headless/no-input edge — fall through to presence checks */ }

  // 2. DOM SELECTORS: participant tiles, self-name, share/present buttons.
  // NOTE: MediaStream-based detection was tested but Google Meet's lobby has
  // active media elements (self-preview audio tracks), causing false positives.
  // Filtering self vs. remote streams is needed — tracked as follow-up.
  //
  // Structural selectors ([data-participant-id], [data-self-name]) do NOT exist in the
  // lobby (see selectors.ts) and do NOT auto-hide — so DOM PRESENCE (count>0), not
  // visibility, is the reliable admitted signal. The waiting-room negative guard above
  // already rules out the lobby, so presence here means we're in the call. Toolbar
  // buttons remain visibility-gated (they legitimately exist disabled in some states).
  const presenceSelectors = new Set(['[data-participant-id]', '[data-self-name]']);
  for (const selector of googleInitialAdmissionIndicators) {
    try {
      if (presenceSelectors.has(selector)) {
        // Real participant present (effects-panel phantom excluded) = positive admitted
        // signal, not just "a tile exists". See countRealParticipantTiles.
        if (selector === '[data-participant-id]') {
          const real = await countRealParticipantTiles(page);
          if (real > 0) {
            log(`✅ Admitted: ${real} real participant tile(s) present (effects phantom excluded)`);
            return true;
          }
          continue;
        }
        const count = await page.locator(selector).count();
        if (count > 0) {
          log(`✅ Found Google Meet admission indicator (DOM presence, auto-hide-proof): ${selector}`);
          return true;
        }
        continue;
      }
      const element = page.locator(selector).first();
      const isVisible = await element.isVisible();
      if (isVisible) {
        const isDisabled = await element.getAttribute('aria-disabled');
        if (isDisabled !== 'true') {
          log(`✅ Found Google Meet admission indicator: ${selector}`);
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
export async function checkForGoogleAdmissionSilent(page: Page): Promise<boolean> {
  return await checkForGoogleAdmissionIndicators(page);
}

// Helper function to check for waiting room indicators. Meet's refusal screen ("You can't join this
// video call", refusal.ts) carries "Return to home screen" too, and can render between a poll's
// refusal check and this one: a refused page is never the waiting room.
export async function checkForWaitingRoomIndicators(page: Page): Promise<boolean> {
  for (const waitingIndicator of googleWaitingRoomIndicators) {
    try {
      const element = await page.locator(waitingIndicator).first();
      if (await element.isVisible()) {
        return !(await checkForGoogleJoinRefused(page));
      }
    } catch {
      continue;
    }
  }
  return false;
}

// The join notice on the page (selectors.ts), if any, and its "Join now". The one place that reads what a
// notice says: a dialog that names recording or transcription is a `recording` notice whatever else it
// says, and while one is up no other notice is offered.
async function readMeetNotice(page: Page): Promise<{ kind: "recording" | "notes"; joinNow: Locator } | null> {
  try {
    const dialogs = page.locator(googleNoticeDialogSelector);
    const recording = dialogs.filter({ hasText: googleRecordingNoticeText }).locator(googleNoticeJoinNowSelector).first();
    if (await recording.isVisible()) return { kind: "recording", joinNow: recording };
    // The locator is resolved again at the click, so it excludes the recording text itself: a dialog
    // whose text changed in between is not clicked.
    const notes = dialogs.filter({ hasText: googleNotesNoticeText, hasNotText: googleRecordingNoticeText })
      .locator(googleNoticeJoinNowSelector).first();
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
// it may answer (the caller holds): one that names recording or transcription needs `acceptRecordingNotice`.
export async function acknowledgeJoinNotice(page: Page, acceptRecordingNotice = false): Promise<boolean> {
  const notice = await readMeetNotice(page);
  if (!notice || (notice.kind === "recording" && !acceptRecordingNotice)) return false;
  try {
    await notice.joinNow.click();
    return true;
  } catch {
    return false;
  }
}

// A Meet prompt over the call or the lobby: a JOIN NOTICE is answered with its "Join now" and admission
// is re-checked on the next pass. Any other prompt is a consent decision the bot does not make: summon
// a human via needs_human_help and keep polling (mirrors the reCAPTCHA "stay for human solve" handling;
// #429 still holds there). Call it after a visible lobby is reported: lifecycle.v1 accepts needs_help from
// awaiting_admission.
async function answerMeetPrompt(page: Page, botConfig: BotConfig): Promise<void> {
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
async function throwIfRecordingNoticeUnanswered(page: Page): Promise<void> {
  if ((await readMeetNotice(page))?.kind !== "recording") return;
  throw new AdmissionError("denial",
    `${GOOGLE_RECORDING_NOTICE}: Google Meet is recording or transcribing this call and asks each participant to accept that before joining; ` +
    "nobody answered for the bot. Set VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE=1 to let bots accept it");
}

// Terminal admission verdicts carry an honest reason: a host denial says so, and an
// unsolved captcha says THAT — both map to AdmissionError("denial") (PERMANENT, no
// re-knock), which the JoinDriver records as `awaiting_admission_rejected`.
const REJECTION_MESSAGE: Record<GoogleRejectionReason, string> = {
  host_denial: "Bot admission was rejected by meeting admin",
  error_page: "Bot admission was rejected by meeting admin",
  captcha_unsolved: `Bot faced a reCAPTCHA challenge that went unsolved for ${Math.round(CAPTCHA_SOLVE_GRACE_MS / 1000)}s alongside a rejection screen`,
};

async function throwIfGoogleAdmissionRejected(page: Page, context: string): Promise<void> {
  const verdict = await classifyGoogleRejection(page);
  if (verdict.rejected) {
    log(`🚨 Bot admission concluded terminal for the Google Meet meeting (${verdict.reason}, ${context})`);
    throw new AdmissionError("denial", REJECTION_MESSAGE[verdict.reason!]);
  }
}

// Meet ended the knock itself: the "No one responded" screen, or the page already left
// meet.google.com for workspace.google.com (where that screen sends the bot after its 60 s countdown). Either way the host
// never admitted the bot, so the wait is a lobby timeout, never "no meeting indicators found".
export async function checkForGoogleKnockExpired(page: Page): Promise<string | null> {
  try {
    const url = typeof (page as any).url === "function" ? page.url() : "";
    let host = "";
    try { host = url ? new URL(url).hostname : ""; } catch { host = ""; }
    // Only the landing that screen sends the bot to: a sign-in or other off-Meet page is not this.
    if (host === "workspace.google.com") return `redirected off Google Meet to ${host}`;
    for (const selector of googleKnockExpiredIndicators) {
      const visible = await page.locator(selector).first().isVisible().catch(() => false);
      if (visible) return 'Meet showed "No one responded to your request to join the call"';
    }
  } catch {
    // An unreadable page is not evidence of an expired knock.
  }
  return null;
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

// New function to wait for Google Meet meeting admission (canonical Teams-style)
export async function waitForGoogleMeetingAdmission(
  page: Page,
  timeout: number,
  botConfig: BotConfig
): Promise<boolean> {
  try {
    log("Waiting for Google Meet meeting admission...");
    
    // Take screenshot at start of admission check
    await page.screenshot({ path: '/app/storage/screenshots/bot-checkpoint-1-admission-start.png', fullPage: true });
    log("📸 Screenshot taken: Start of admission check");
    
    // FIRST: Check if bot is already admitted (no waiting room needed)
    log("Checking if bot is already admitted to the Google Meet meeting...");
    
    // Check for any visible admission indicator (multiple selectors for robustness)
    // If meeting controls are visible, the bot is admitted — lobby indicators are unreliable
    const initialAdmissionFound = await checkForGoogleAdmissionIndicators(page, botConfig.acceptRecordingNotice);

    if (initialAdmissionFound) {
      log(`Found Google Meet admission indicator: visible meeting controls - Bot is already admitted to the meeting!`);
      
      // Take screenshot when already admitted
      await page.screenshot({ path: '/app/storage/screenshots/bot-checkpoint-2-admitted.png', fullPage: true });
      log("📸 Screenshot taken: Bot confirmed already admitted to meeting");
      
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
    
    const waitingRoomVisible = await checkForWaitingRoomIndicators(page);
    
    if (waitingRoomVisible) {
      log(`Found Google Meet waiting room indicator - Bot is still in waiting room`);
      
      // Take screenshot when waiting room indicator found
      await page.screenshot({ path: '/app/storage/screenshots/bot-checkpoint-4-waiting-room.png', fullPage: true });
      log("📸 Screenshot taken: Bot confirmed in waiting room");
      
      // --- Call awaiting admission callback to notify meeting-api that bot is waiting ---
      await reportWaitingRoom(page, botConfig);
      
      stillInWaitingRoom = true;
    }
    await answerMeetPrompt(page, botConfig);

    // If we're in waiting room, wait for the full timeout period for admission
    if (stillInWaitingRoom) {
      log(`Bot is in Google Meet waiting room. Waiting for ${timeout}ms for admission...`);

      const checkInterval = 2000; // Check every 2 seconds for faster detection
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
          unknownStateDuration += checkInterval;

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
        await page.waitForTimeout(checkInterval);
        log(`Still in Google Meet waiting room... ${Math.round((Date.now() - startTime) / 1000)}s elapsed`);
      }
      
      // After waiting, check if we're still in waiting room using visibility
      const finalWaitingCheck = await checkForWaitingRoomIndicators(page);
      
      if (finalWaitingCheck) {
        await throwIfRecordingNoticeUnanswered(page);
        throw new AdmissionError("lobby_timeout", "Bot is still in the Google Meet waiting room after timeout - not admitted to the meeting");
      }
    } else {
      // Not in waiting room and not admitted yet: actively poll during the timeout
      log(`No waiting room detected. Polling for admission for up to ${timeout}ms...`);
      const checkInterval = 2000;
      const startTime = Date.now();
      let unknownStateDuration2 = 0;
      const effectiveTimeout2 = () => timeout + getEscalationExtensionMs();
      while (Date.now() - startTime < effectiveTimeout2()) {
        // #444 — the `blocked` state is wired (callBlockedCallback), but NOT emitted yet.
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
          return true;
        }

        // If lobby appears later, switch to waiting-room handling by breaking
        const lobbyVisible = await checkForWaitingRoomIndicators(page);
        if (lobbyVisible) {
          log("ℹ️ Waiting room appeared during polling. Switching to waiting-room monitoring...");

          // --- Call awaiting admission callback when waiting room appears during polling ---
          await reportWaitingRoom(page, botConfig);

          stillInWaitingRoom = true;
          unknownStateDuration2 = 0;
          break;
        }

        // A prompt can come up here with no lobby text at all.
        await answerMeetPrompt(page, botConfig);

        // Track unknown state for escalation
        unknownStateDuration2 += checkInterval;
        const elapsedMs = Date.now() - startTime;
        const escalation = checkEscalation(elapsedMs, timeout, unknownStateDuration2);
        if (escalation) {
          await triggerEscalation(botConfig, escalation.reason);
        }

        await page.waitForTimeout(checkInterval);
        log(`Polling for Google Meet admission... ${Math.round((Date.now() - startTime) / 1000)}s elapsed`);
      }

      if (stillInWaitingRoom) {
        // Re-run the waiting room loop with the remaining time
        const checkInterval = 2000;
        const startTime2 = Date.now();
        while (Date.now() - startTime2 < timeout) {
          await throwIfGoogleJoinRefused(page, "late waiting-room polling");
          await throwIfGoogleAdmissionRejected(page, "late waiting-room polling");
          await throwIfGoogleKnockExpired(page, "late waiting-room polling");

          const stillWaiting = await checkForWaitingRoomIndicators(page);
          if (!stillWaiting) {
            const admissionFound2 = await checkForGoogleAdmissionIndicators(page, botConfig.acceptRecordingNotice);
            if (admissionFound2) return true;
          }
          await answerMeetPrompt(page, botConfig);
          const escalation = checkEscalation(Date.now() - startTime2, timeout, 0);
          if (escalation) await triggerEscalation(botConfig, escalation.reason);
          await page.waitForTimeout(checkInterval);
        }
      }
    }
    
    // Final check after waiting/polling
    log("Performing final admission check after waiting/polling window...");
    const finalAdmissionFound = await checkForGoogleAdmissionIndicators(page, botConfig.acceptRecordingNotice);
    const finalLobbyVisible = await checkForWaitingRoomIndicators(page);
    if (finalAdmissionFound && !finalLobbyVisible) {
      await page.screenshot({ path: '/app/storage/screenshots/bot-checkpoint-2-admitted.png', fullPage: true });
      log("📸 Screenshot taken: Bot confirmed admitted to meeting");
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
    await page.screenshot({ path: '/app/storage/screenshots/bot-checkpoint-3-no-indicators.png', fullPage: true });
    log("📸 Screenshot taken: No meeting indicators found after timeout");
    await throwIfRecordingNoticeUnanswered(page);
    if (lobbyStillVisible) {
      throw new AdmissionError("lobby_timeout", "Bot is still in the Google Meet waiting room after timeout — host did not admit");
    }
    throw new AdmissionError("join_failure", "Bot failed to join the Google Meet meeting — no meeting indicators found within timeout");

  } catch (error: any) {
    // Re-throw AdmissionError instances unchanged so callers can inspect outcome.
    if (error instanceof AdmissionError) throw error;
    throw new AdmissionError("join_failure",
      `Bot was not admitted into the Google Meet meeting within the timeout period: ${error.message}`
    );
  }
}
