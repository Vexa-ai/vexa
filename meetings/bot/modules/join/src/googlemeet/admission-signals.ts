/**
 * The single reads of the page that the admission wait is made of: in the call, in the waiting room,
 * knock expired.
 *
 * Each answers one question and decides nothing; admission.ts puts them in order.
 */
import { Page } from "playwright";
import { log } from "../_host";
import {
  googleInitialAdmissionIndicators, googleWaitingRoomIndicators,
  googleKnockExpiredIndicators,
} from "./selectors";
import { redactMeetingUrl } from "../shared/url-redaction";
import { checkForGoogleJoinRefused } from "./refusal";
import { hasConsentPrompt, acknowledgeJoinNotice } from "./join-notice";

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
    // Counts only: the tiles carry participants' names, which do not belong in a log.
    const tiles = await page.locator("[data-participant-id]").evaluateAll(els => els.length).catch(() => 0);
    const self = await page.locator("[data-self-name]").evaluateAll(els => els.length).catch(() => 0);
    const recaptchaFrames = page.frames().filter(f => (f.url() || "").includes("/recaptcha/")).length;
    const realTiles = await countRealParticipantTiles(page);
    log(`🔎 [ADMIT-DUMP ${tag}] url=${url} waitingRoom=${wr} realTiles=${realTiles} participantTiles=${tiles} selfName=${self} recaptchaFrames=${recaptchaFrames}`);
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
