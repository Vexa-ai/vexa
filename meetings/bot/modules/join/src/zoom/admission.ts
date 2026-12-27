import { AdmissionError } from '../shared/admission';
import { Page } from "playwright";
import { log, callAwaitingAdmissionCallback, joinPolicy } from "../_host";
import { BotConfig } from "../_host";
import { checkEscalation, triggerEscalation, getEscalationExtensionMs } from "../shared/escalation";
import {
  zoomLeaveButtonSelector,
  zoomInMeetingMarkers,
  zoomLobbySentences,
  zoomMeetingAppSelector,
  zoomPreJoinMarkers,
  zoomPreJoinTexts,
  zoomWaitingRoomTexts,
  zoomRemovalTexts,
  zoomBotBlockTexts,
  zoomSignInToJoinText,
} from "./selectors";
import { dismissZoomPopups } from "./leave";
import { readZoomWindow } from "./window";

/** What a run says that Zoom's anti-bot wall ended. The caller reads it, so it names nobody who did not refuse and no way in
 *  that Vexa does not have. The code in it is what the evidence of the join is sorted by. */
export const ZOOM_BOT_WALL_MESSAGE =
  '[Zoom Web] zoom_requires_rtms: Zoom refused the bot because it is automated; nobody in the meeting was asked to let it in';

/** What a run says that ended on Zoom's "Joining Meeting Timeout or Browser restriction" window. Zoom does not say which of
 *  the two it was, so this names nobody. The code in it is what the evidence of the join is sorted by. */
export const ZOOM_JOIN_FAILED_MESSAGE =
  '[Zoom Web] zoom_join_failed: Zoom showed its window "Joining Meeting Timeout or Browser restriction"; the bot was never in the call';

/** What a run says whose wait ended while Zoom's page showed the call under a window the bot does not know. The bot may have
 *  been let in, so this names nobody. */
export const ZOOM_PAGE_COVERED_MESSAGE =
  '[Zoom Web] zoom_page_covered: when the wait ended, Zoom showed the call under a window that the bot does not know, so the bot could not tell that it was in';

/** Reads in a row that must show that window, so that one on its way out of the page does not end the wait. */
const NOT_IN_CALL_READS = 2;

/**
 * Detect Zoom's post-Join anti-bot wall.
 *
 * After the bot clicks Join, Zoom may serve an admission-phase wall instead of
 * the waiting room or the meeting:
 *   "We detected you may be a bot. Automated bots aren't allowed to join this
 *    meeting or webinar and must use Zoom RTMS. … Sign in to join" + reCAPTCHA.
 *
 * It came from a datacenter IP and from a residential one on the same meeting,
 * so it is NOT IP reputation. It is not a setting of the meeting alone either:
 * of two bots sent to one meeting, one got the wall and the other came in.
 * The path the wall itself points to is Zoom RTMS (Realtime Media Streams), a
 * server-side API that Vexa has no connection to — so there is no honest
 * in-browser way past it. We detect it and FAIL FAST with a structured reason
 * (`zoom_requires_rtms`) instead of polling "waiting for admission" forever.
 *
 * Case-insensitive substring scan of the live page text against the known wall
 * phrases (selectors.ts: zoomBotBlockTexts). Returns the matched phrase, or null.
 */
async function detectZoomBotBlock(page: Page): Promise<string | null> {
  try {
    return await page.evaluate((phrases: string[]) => {
      const body = (document.body?.innerText || '').replace(/\s+/g, ' ').toLowerCase();
      for (const p of phrases) {
        if (body.includes(p.toLowerCase())) return p;
      }
      return null;
    }, zoomBotBlockTexts);
  } catch {
    return null;
  }
}

/** Does the page ask the bot to sign in, with none of the anti-bot wall's own words beside it? */
async function showsSignInOnly(page: Page): Promise<boolean> {
  try {
    return await page.evaluate((phrase: string) =>
      (document.body?.innerText || '').replace(/\s+/g, ' ').toLowerCase().includes(phrase), zoomSignInToJoinText);
  } catch {
    return false;
  }
}

/** Text compared as Zoom may render it: apostrophes straightened, whitespace collapsed, case ignored. */
const plainText = (s: string): string =>
  s.replace(/[\u2018\u2019\u201B\u02BC]/g, "'").replace(/\s+/g, ' ').toLowerCase();

/**
 * Does the page show one of the waiting-room sentences? Zoom renders "We've let them know you're
 * here" with a curly apostrophe and in separate elements, which an exact substring match misses,
 * and a missed waiting room reads as "admitted" through showsMeeting's fallbacks.
 *
 * The page function repeats plainText's steps instead of naming a helper: a loader that keeps
 * function names wraps a named inner function in `__name`, which does not exist in the page.
 */
async function bodyHasWaitingRoomText(page: Page): Promise<boolean> {
  return page.evaluate((texts: string[]) => {
    const body = (document.body?.innerText || '')
      .replace(/[\u2018\u2019\u201B\u02BC]/g, "'").replace(/\s+/g, ' ').toLowerCase();
    return texts.some((t) => body.includes(t));
  }, zoomWaitingRoomTexts.map(plainText));
}

/**
 * Does the page look like the meeting? What stands over it is readAdmission's to judge. Signals, strongest first:
 *
 *   1. The Leave button is VISIBLE: the footer is showing, and it never renders in the lobby.
 *   2. An in-meeting footer control is PRESENT (zoomInMeetingMarkers). Presence, not visibility:
 *      Zoom hides its toolbar a few seconds after admission.
 *   3. The meeting shell (.meeting-app) is visible. Weak: Zoom draws the waiting room inside it.
 *
 * What overrules them:
 *   - The pre-join page overrules 2 and 3: any shared pre-join control (both web clients), a
 *     passcode field, or the pre-join copy. A bot on the passcode screen is not in the meeting.
 *   - A full waiting-room sentence (zoomLobbySentences) overrules 2 and 3.
 *   - A generic waiting phrase ("Please wait", "waiting room") overrules 3 only. Zoom shows the same
 *     words inside the meeting, in audio-connecting toasts and host notices.
 */
async function showsMeeting(page: Page): Promise<boolean> {
  try {
    const leaveBtn = page.locator(zoomLeaveButtonSelector).first();
    if (await leaveBtn.isVisible({ timeout: 500 })) return true;

    // One evaluate, so every signal reads the same DOM snapshot.
    const state = await page.evaluate((cfg) => {
      // plainText's steps, spelled out: a named helper does not exist in the page.
      const text = (document.body?.innerText || '')
        .replace(/[\u2018\u2019\u201B\u02BC]/g, "'").replace(/\s+/g, ' ').toLowerCase();
      return {
        inMeeting: cfg.inMeeting.some((s) => !!document.querySelector(s)),
        preJoin: cfg.preJoin.some((s) => !!document.querySelector(s))
          || cfg.preJoinTexts.some((t) => text.includes(t)),
        lobbySentence: cfg.lobbySentences.some((t) => text.includes(t)),
        waitingPhrase: cfg.waitingTexts.some((t) => text.includes(t)),
      };
    }, {
      inMeeting: zoomInMeetingMarkers,
      preJoin: zoomPreJoinMarkers,
      preJoinTexts: zoomPreJoinTexts,
      lobbySentences: zoomLobbySentences.map(plainText),
      waitingTexts: zoomWaitingRoomTexts.map(plainText),
    });

    if (state.preJoin || state.lobbySentence) return false;
    if (state.inMeeting) return true;
    if (state.waitingPhrase) return false;
    return await page.locator(zoomMeetingAppSelector).first().isVisible({ timeout: 500 });
  } catch {
    return false;
  }
}

/**
 * Is the bot in the meeting?
 *   in          — the page shows the meeting, and nothing over it but what Zoom shows over a running call.
 *   covered     — it shows the meeting under a window the bot does not know: not in yet.
 *   not_in_call — Zoom's own window says that the bot is not in the call, whatever the page under it shows.
 *   out         — anything else.
 * The window is read last, so that one which comes up together with the Leave button is seen.
 */
async function readAdmission(page: Page): Promise<{ is: 'in' | 'covered' | 'not_in_call' | 'out'; under?: string[] }> {
  const meeting = await showsMeeting(page);
  try {
    const window = await readZoomWindow(page);
    if (window.state === 'not_in_call') return { is: 'not_in_call' };
    if (!meeting) return { is: 'out' };
    return window.state === 'unknown' ? { is: 'covered', under: window.unknown } : { is: 'in' };
  } catch {
    return { is: 'out' };
  }
}

/**
 * Check if the bot is currently in the waiting room.
 * Zoom waiting room shows specific text strings — no unique CSS class.
 */
async function isInWaitingRoom(page: Page): Promise<boolean> {
  try {
    for (const text of zoomWaitingRoomTexts) {
      const el = page.locator(`text=${text}`).first();
      const visible = await el.isVisible({ timeout: 300 }).catch(() => false);
      if (visible) return true;
    }
    // Also check via JS text scan (more reliable for partial matches)
    return await bodyHasWaitingRoomText(page);
  } catch {
    return false;
  }
}

/**
 * Check if the bot was rejected / meeting ended.
 */
async function isRejectedOrEnded(page: Page): Promise<boolean> {
  try {
    return await page.evaluate((texts: string[]) => {
      const bodyText = document.body.innerText || '';
      return texts.some(t => bodyText.includes(t));
    }, zoomRemovalTexts);
  } catch {
    return false;
  }
}

export async function waitForZoomMeetingAdmission(
  page: Page,
  timeoutMs: number,
  botConfig: BotConfig
): Promise<boolean> {
  if (!page) throw new Error('[Zoom Web] Page required for admission check');

  log('[Zoom Web] Checking admission state...');

  // Fast path: already admitted (host was present and let us in immediately).
  // showsMeeting() rules out the waiting room before its weaker fallbacks fire,
  // so an 'in' here means the bot is genuinely in the meeting.
  let admission = await readAdmission(page);
  if (admission.is === 'in') {
    log('[Zoom Web] Bot immediately admitted (no waiting room detected)');
    return true;
  }

  // Terminal anti-bot wall ("automated bots aren't allowed"), served in the
  // admission phase. It renders immediately after Join, so check before the
  // poll loop and fail fast — otherwise the bot loops "waiting for admission"
  // forever (the wall never becomes the waiting room or the meeting).
  {
    const wall = await detectZoomBotBlock(page);
    if (wall) {
      log(`[Zoom Web] 🚫 Anti-bot wall detected (matched: "${wall}") — Zoom does not let the bot in. Failing fast.`);
      // Zoom's own verdict on this bot: knocking again at once is no way past it, so the run is over. It is not
      // reported as `blocked` first: nobody can help it.
      throw new AdmissionError('denial', ZOOM_BOT_WALL_MESSAGE);
    }
  }

  // Check if in waiting room. A page that shows the call is not one, whatever its notices say.
  const inWaiting = admission.is !== 'covered' && await isInWaitingRoom(page);
  if (inWaiting) {
    log('[Zoom Web] Bot is in waiting room — waiting for host admission');
    try {
      await callAwaitingAdmissionCallback(botConfig);
    } catch (e: any) {
      log(`[Zoom Web] Warning: awaiting_admission callback failed: ${e.message}`);
    }
  }

  // Poll loop
  const startTime = Date.now();
  const pollInterval = joinPolicy().zoom.admissionPollMs;
  let unknownStateDuration = 0;
  let signInOnlyReads = 0;
  let notInCallReads = 0;
  const namedWindows = new Set<string>();
  const effectiveTimeout = () => timeoutMs + getEscalationExtensionMs();

  while (Date.now() - startTime < effectiveTimeout()) {
    await page.waitForTimeout(pollInterval);

    if (await isRejectedOrEnded(page)) {
      log('[Zoom Web] Bot was rejected or meeting ended during admission wait');
      throw new AdmissionError('denial', 'Bot was rejected from the Zoom meeting or meeting ended');
    }

    // Anti-bot wall can also appear a beat after Join (the reCAPTCHA frame and
    // wall text stream in just after the page transition). Re-scan each poll so
    // we end the run instead of accruing unknown-state time.
    const wall = await detectZoomBotBlock(page);
    if (wall) {
      log(`[Zoom Web] 🚫 Anti-bot wall detected during poll (matched: "${wall}") — Zoom does not let the bot in. Failing fast.`);
      throw new AdmissionError('denial', ZOOM_BOT_WALL_MESSAGE);
    }

    admission = await readAdmission(page);
    if (admission.is === 'in') {
      log('[Zoom Web] Bot admitted — Leave button now visible');
      return true;
    }
    notInCallReads = admission.is === 'not_in_call' ? notInCallReads + 1 : 0;
    if (notInCallReads >= NOT_IN_CALL_READS) {
      log('[Zoom Web] Zoom says that the bot is not in the call (joining timed out, or the browser is restricted)');
      throw new AdmissionError('join_failure', ZOOM_JOIN_FAILED_MESSAGE);
    }
    const covered = admission.is === 'covered';
    if (covered) {
      // The same sweep as in a call closes what it can. The page is then read afresh on the next poll, never at once:
      // closing a window of Zoom's can also be what takes the page away.
      for (const kind of admission.under ?? []) {
        if (namedWindows.has(kind)) continue;
        namedWindows.add(kind);
        log(`[Zoom Web] The page shows the call under a window the bot does not know (${kind}) — not in yet`);
      }
      await dismissZoomPopups(page).catch(() => {});
    }

    // Track unknown state (neither admitted, nor waiting room, nor rejected)
    const inWaitingNow = !covered && await isInWaitingRoom(page);
    if (!inWaitingNow) {
      unknownStateDuration += pollInterval;
    } else {
      unknownStateDuration = 0;
    }

    // "Sign in to join" without the wall's own words: the meeting admits only signed-in users. Two reads in a row,
    // since the wall's text may still be coming in around it. Only for a guest: a signed-in bot that ended so would have
    // its saved account marked as signed out, which this page does not prove.
    signInOnlyReads = !botConfig.authenticated && !inWaitingNow && (await showsSignInOnly(page)) ? signInOnlyReads + 1 : 0;
    if (signInOnlyReads >= 2) {
      throw new AdmissionError('auth_session_missing', '[Zoom Web] auth_required: Zoom asks the bot to sign in; this meeting lets in only signed-in Zoom users');
    }

    // Escalation check. Under an unknown window nobody has to let the bot in, so it never asks for help because the waiting
    // room's time runs out, only because something it does not know is in its way.
    const elapsedMs = Date.now() - startTime;
    const escalation = checkEscalation(covered ? 0 : elapsedMs, timeoutMs, unknownStateDuration);
    if (escalation) {
      await triggerEscalation(botConfig, escalation.reason);
    }

    const elapsed = Math.round(elapsedMs / 1000);
    log(`[Zoom Web] Still waiting for admission... ${elapsed}s elapsed`);
  }

  // What the page showed last decides whose the end is: neither of these is a host who did not answer.
  if (admission.is === 'covered') throw new AdmissionError('join_failure', ZOOM_PAGE_COVERED_MESSAGE);
  if (admission.is === 'not_in_call') throw new AdmissionError('join_failure', ZOOM_JOIN_FAILED_MESSAGE);
  throw new AdmissionError('lobby_timeout', `[Zoom Web] Bot not admitted within ${effectiveTimeout()}ms timeout`);
}

export async function checkForZoomAdmissionSilent(page: Page): Promise<boolean> {
  if (!page) return false;
  // Retry (join_policy zoom.admissionCheckTries): the DOM is briefly in neither state while Zoom
  // swaps the lobby for the call. The caller leaves the meeting on `false`, so a slow answer is
  // cheaper than a wrong one.
  const tries = joinPolicy().zoom.admissionCheckTries;
  for (let attempt = 0; attempt < tries; attempt++) {
    if ((await readAdmission(page)).is === 'in') return true;
    if (attempt < tries - 1) {
      await page.waitForTimeout(1500);
    }
  }
  return false;
}
