/**
 * Is this page a "no", and whose: the host's, an error page's, or a captcha nobody solved.
 *
 * The rejection selectors mix explicit denial text with generic error buttons that also render on
 * Google's block pages. Only the generic kind may wait for a captcha to be solved; the host's "no"
 * stands whatever else is on the page.
 */
import { Page } from "playwright";
import { log, joinPolicy } from "../_host";
import { googleRejectionIndicators } from "./selectors";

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
const captchaSolveMs = () => joinPolicy().google_meet.captchaSolveMs;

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
 *     but only within join_policy captchaSolveMs of the first suppression.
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
          if (waited < captchaSolveMs()) {
            log(`🤖 Live reCAPTCHA challenge alongside ambiguous indicator "${selector}" — treating as bot-detection, NOT admin rejection. Staying for manual/agent solve (${Math.round(waited / 1000)}s/${Math.round(captchaSolveMs() / 1000)}s).`);
            return { rejected: false, reason: null, selector };
          }
          captchaSuppressionSince.delete(page as unknown as object);
          log(`⏱️ reCAPTCHA stay-for-solve bound exceeded (${Math.round(waited / 1000)}s > ${Math.round(captchaSolveMs() / 1000)}s) with "${selector}" still on screen — concluding terminal instead of polling forever.`);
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

// Terminal admission verdicts carry an honest reason: a host denial says so, an error page
// says Meet showed an error, and an unsolved captcha says THAT — all map to
// AdmissionError("denial") (PERMANENT, no re-knock), which the JoinDriver records as
// `awaiting_admission_rejected`.
export const REJECTION_MESSAGE: Record<GoogleRejectionReason, string> = {
  host_denial: "Bot admission was rejected by meeting admin",
  error_page: "google_meet_error_page: Google Meet showed an error page instead of the meeting; no refusal by the host was seen",
  get captcha_unsolved() { return `Bot faced a reCAPTCHA challenge that went unsolved for ${Math.round(captchaSolveMs() / 1000)}s alongside a rejection screen`; },
};
