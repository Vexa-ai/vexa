import { Page } from "playwright";
import { log, joinPolicy } from "../_host";
import { zoomChatSelectors, zoomLeaveButtonSelector, zoomNoticeSelectors, zoomRemovalTexts } from "./selectors";
import { dismissZoomPopups, readZoomEndModal } from "./leave";
import { logUnknownWindows, readZoomWindow } from "./window";
import { onZoom } from "./hosts";
import { redactMeetingUrl } from '../shared/url-redaction';

/**
 * Starts polling for removal/end-of-meeting events.
 * Returns a cleanup function that stops polling.
 */
// Page titles that indicate Zoom redirected away from the meeting (to sign-in or join page)
const zoomPostMeetingTitles = ['Zoom', 'Join a Meeting - Zoom', 'Join Meeting - Zoom'];

// URL patterns that are part of Zoom's normal join/audio-init redirect sequence.
// These should NOT trigger removal — they are transient navigations during the handshake.
const ZOOM_AUDIO_INIT_URL_PATTERNS = [
  /\/wc\/\d+\/join/,    // /wc/{id}/join — pre-join page revisited during audio handshake
  /\/wc\/\d+\/start/,   // /wc/{id}/start — host start page redirect
  /\/wc-loading\//,     // Web client loading screen
  /\/wc\/\d+\/videomeeting/, // Video meeting start redirect
];

function isZoomAudioInitUrl(url: string): boolean {
  return ZOOM_AUDIO_INIT_URL_PATTERNS.some(pattern => pattern.test(url));
}

/** Reads in a row that must show a removal text, so that text on its way in or out of the page is not one. */
const REMOVAL_TEXT_READS = 2;

/** What the page itself is asked: which removal text a notice of Zoom's own holds. */
export const zoomRemovalTextQuery = {
  texts: zoomRemovalTexts,
  leaveButton: zoomLeaveButtonSelector,
  notices: zoomNoticeSelectors.join(', '),
  chat: zoomChatSelectors.join(', '),
};

/**
 * Runs in the page. While the Leave button is in the page (Zoom hides its toolbar, so shown or not) only a notice
 * over the call is read, afterwards the whole page; what the chat holds is never counted.
 */
export function findZoomRemovalText({ texts, leaveButton, notices, chat }: typeof zoomRemovalTextQuery): string | null {
  const places = document.querySelector(leaveButton)
    ? [...document.querySelectorAll<HTMLElement>(notices)].filter((el) => el.getClientRects().length > 0 && !el.closest(chat))
    : [document.body];
  const written = [...document.querySelectorAll<HTMLElement>(chat)]
    .filter((el) => el.getClientRects().length > 0 && !el.parentElement?.closest(chat));
  return texts.find((text) => places.some((place) => (place.innerText || '').split(text).length - 1
    > written.reduce((n, el) => n + (place.contains(el) ? el.innerText.split(text).length - 1 : 0), 0))) ?? null;
}

export function startZoomRemovalMonitor(
  page: Page | null,
  onRemoval?: () => void | Promise<void>
): () => void {
  if (!page) return () => {};

  let stopped = false;
  let consecutiveLeaveButtonMisses = 0;
  let removalTextReads = 0;
  let notInCallReads = 0;
  // removalMisses: consecutive misses before acting (3 = 9 s). removalGraceMs: Zoom audio init can take 10-15 s with slow networks.
  const { removalMisses, removalGraceMs } = joinPolicy().zoom;
  const joinedAtMs = Date.now();

  const triggerRemoval = async (reason: string) => {
    if (stopped) return;
    stopped = true;
    const elapsed = ((Date.now() - joinedAtMs) / 1000).toFixed(1);
    log(`[Zoom Web] REMOVAL TRIGGERED (${elapsed}s after join): ${reason}`);
    log(`[Zoom Web] Current URL at removal: ${redactMeetingUrl(page.url())}`);
    const title = await page.title().catch(() => '<unknown>');
    log(`[Zoom Web] Current title at removal: "${title}"`);
    onRemoval && await onRemoval();
  };

  // Fast path: detect navigation away from the meeting page immediately via framenavigated.
  // Zoom redirects to /wc/{id}/join or zoom.us/signin when the meeting ends without a modal.
  const onNavigated = (frame: any) => {
    if (stopped || frame !== page.mainFrame()) return;
    const url: string = frame.url();
    if (!url || url.startsWith('about:')) return;
    const elapsed = ((Date.now() - joinedAtMs) / 1000).toFixed(1);

    // Grace period: Zoom performs internal redirects during audio init handshake
    // right after join. Ignore navigations during this window to avoid false ejection.
    if (Date.now() - joinedAtMs < removalGraceMs) {
      log(`[Zoom Web] Ignoring navigation during grace period (${elapsed}s after join): ${redactMeetingUrl(url)}`);
      return;
    }

    // Always ignore known audio-init redirect URLs regardless of grace period.
    // These patterns appear during Zoom's audio handshake which can extend beyond the grace window.
    if (isZoomAudioInitUrl(url)) {
      log(`[Zoom Web] Ignoring audio-init redirect URL (${elapsed}s after join): ${redactMeetingUrl(url)}`);
      return;
    }

    // Any navigation away from Zoom's domains means the meeting ended
    // (covers company SSO redirects, homepages, sign-in pages, etc.)
    if (!onZoom(url)) {
      triggerRemoval(`Navigation away from Zoom domain: ${redactMeetingUrl(url)}`);
    } else if (url.includes('/signin') || url.includes('/login')) {
      // Explicit sign-in redirect — meeting definitely ended
      triggerRemoval(`Navigation to Zoom sign-in: ${redactMeetingUrl(url)}`);
    } else if (url.includes('/wc/') && !url.includes('/meeting')) {
      // Non-meeting /wc/ URL — but only if it's not a known init pattern
      log(`[Zoom Web] Suspicious non-meeting /wc/ URL (${elapsed}s after join): ${redactMeetingUrl(url)} — deferring to polling`);
      // Don't trigger immediately — let the polling loop confirm via Leave button absence
    }
  };
  page.on('framenavigated', onNavigated);

  const poll = async () => {
    if (stopped || !page || page.isClosed()) return;

    try {
      // Zoom's window that the bot is not in the call: the connection is lost or the call is over. It may show for a moment
      // while Zoom reconnects, so it counts once it stays, as a missing Leave button does.
      const window = await readZoomWindow(page);
      logUnknownWindows(page, window);
      notInCallReads = window.notInCall ? notInCallReads + 1 : 0;
      if (notInCallReads >= removalMisses) {
        await triggerRemoval(`Zoom's window says that the bot is not in the call, ${notInCallReads} reads in a row`);
        return;
      }

      // Check for end-of-meeting modal (zm-modal-body-title) before the popup sweep, which must not hide it
      const trimmed = await readZoomEndModal(page);
      if (trimmed !== null) {
        const isRemoval = zoomRemovalTexts.some(t => trimmed.includes(t));
        if (isRemoval) {
          await triggerRemoval(`Removal/end modal detected: "${trimmed}"`);
          return;
        } else {
          log(`[Zoom Web] Ignoring non-removal modal: "${trimmed}"`);
        }
      }

      // Check the page's own notices for removal phrases
      const detected = await page.evaluate(findZoomRemovalText, zoomRemovalTextQuery).catch(() => null);
      removalTextReads = detected ? removalTextReads + 1 : 0;

      if (removalTextReads >= REMOVAL_TEXT_READS) {
        await triggerRemoval(`Removal detected via text: "${detected}"`);
        return;
      }

      // Sweep benign Zoom popups off the meeting on every poll — the "mic is muted" advisory, the AI
      // Companion notice, feature tips — so they don't linger over the call or the server-side recording.
      // dismissZoomPopups is text/selector-anchored, no-ops when absent, and leaves an end modal alone. A removal
      // text just read stays where it is for the read that confirms it.
      if (!detected) await dismissZoomPopups(page).catch(() => {});

      // Check if Leave button disappeared — require consecutive misses to avoid
      // false positives from Zoom UI transitions (popups, tooltips, feature tips).
      const leaveVisible = await page.locator(zoomLeaveButtonSelector).first()
        .isVisible({ timeout: 300 }).catch(() => false);
      if (!leaveVisible) {
        consecutiveLeaveButtonMisses++;
        const url = page.url();
        const title = await page.title().catch(() => '');
        const elapsed = ((Date.now() - joinedAtMs) / 1000).toFixed(1);
        log(`[Zoom Web] Leave button miss #${consecutiveLeaveButtonMisses} (${elapsed}s after join) — URL: ${redactMeetingUrl(url)}, title: "${title}"`);

        // During grace period or on audio-init URLs, don't act on Leave button absence.
        // Zoom's UI hasn't fully loaded yet — Leave button simply doesn't exist.
        if (Date.now() - joinedAtMs < removalGraceMs || isZoomAudioInitUrl(url)) {
          log(`[Zoom Web] Suppressing Leave button miss — still in grace/audio-init phase`);
        } else {
          // Navigated off Zoom entirely — immediate exit (no counter needed)
          if (url && !url.startsWith('about:') && !onZoom(url)) {
            await triggerRemoval(`Leave button gone and URL left Zoom domain: ${redactMeetingUrl(url)}`);
            return;
          }
          // Redirected to sign-in — immediate exit
          if (url.includes('/signin') || url.includes('/login')) {
            await triggerRemoval(`Leave button gone and redirected to sign-in: ${redactMeetingUrl(url)}`);
            return;
          }
          // For other conditions, only act after consecutive misses
          if (consecutiveLeaveButtonMisses >= removalMisses) {
            // Redirected away from meeting page within Zoom
            if (url.includes('/wc/') && !url.includes('/meeting')) {
              await triggerRemoval(`Leave button gone ${consecutiveLeaveButtonMisses}x and URL is non-meeting: ${redactMeetingUrl(url)}`);
              return;
            }
            // Error page or blank
            if (title === 'Error - Zoom' || title === '') {
              await triggerRemoval(`Leave button gone ${consecutiveLeaveButtonMisses}x and page shows error (title="${title}")`);
              return;
            }
            // Generic post-meeting title
            if (zoomPostMeetingTitles.includes(title)) {
              await triggerRemoval(`Leave button gone ${consecutiveLeaveButtonMisses}x and post-meeting title: "${title}"`);
              return;
            }
          }
        }
      } else {
        if (consecutiveLeaveButtonMisses > 0) {
          log(`[Zoom Web] Leave button recovered after ${consecutiveLeaveButtonMisses} miss(es)`);
        }
        consecutiveLeaveButtonMisses = 0;
      }
    } catch {
      // Page navigated away or context destroyed
      await triggerRemoval('Exception in removal poll — page likely navigated away');
      return;
    }

    if (!stopped) {
      setTimeout(poll, 3000);
    }
  };

  setTimeout(poll, 3000);

  return () => {
    stopped = true;
    page.off('framenavigated', onNavigated);
    log('[Zoom Web] Removal monitor stopped');
  };
}
