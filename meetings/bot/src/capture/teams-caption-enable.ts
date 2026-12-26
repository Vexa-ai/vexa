/**
 * Switching Teams live captions on through the meeting's own menu, only when a setting asks for it.
 */
import type { Page } from '@vexa/remote-browser';

/**
 * Captions are OFF by default (since 2026-08-11), reversing the earlier default.
 *
 * Enabling them meant the bot clicking through the meeting's own UI — changing what the humans in
 * the room see — to obtain a name source. That trade is no longer worth making, because it was
 * measured and the source turned out to be redundant: replaying the m30, m34 and m36 tapes with
 * caption evidence WITHHELD produced byte-identical naming on all three (m34's per-track evidence
 * 7132/10372/82831 ms either way, m36's 46923 ms either way). Every track that captions helped name
 * was already named by the DOM and the roster. The lane paid a visible intrusion for nothing.
 *
 * The code path is kept and unchanged, behind this flag: set VEXA_TEAMS_ENABLE_CAPTIONS=1 to switch
 * it back on. It is a second, independent attribution source and is worth having available — for a
 * tenant whose outline never renders, or the next time a fixture argues for it. What it may no
 * longer do is switch itself on in somebody's meeting by default.
 *
 * A meeting where captions are already on is unaffected: this governs whether the BOT enables them,
 * not whether the reader consumes what it finds.
 */
export const TEAMS_ENABLE_CAPTIONS = process.env.VEXA_TEAMS_ENABLE_CAPTIONS === '1';
/** How many times to try the menu path before giving up (each attempt is ~3 s of UI waits). */
const TEAMS_ENABLE_CAPTIONS_ATTEMPTS = Math.max(1, Number(process.env.VEXA_TEAMS_ENABLE_CAPTIONS_ATTEMPTS || 3));

/** Outcome of one enable attempt. `already-on` and `clicked` are successes; `failed` carries WHY,
 *  because "captions never appeared" has two very different causes — the menu path changed, or the
 *  tenant blocks captions — and only the reason distinguishes them on the first live run. */
export interface TeamsCaptionEnableResult {
  outcome: 'already-on' | 'clicked' | 'failed';
  reason?: 'more-button-unreachable' | 'menu-item-not-found' | 'error';
  /** Bounded, human-readable context (the visible menu items, or the error string). */
  detail?: string;
}

/** The typed observation the bridge logs when captions could not be switched on. It mirrors the
 * page-side caption observations' shape so both halves of the CC lane read as one stream in the
 * logs — it is declared HERE rather than imported because the bot may not import the page-side
 * brick (gate:isolation); page code crosses this boundary as plain values only. */
export interface TeamsCaptionsEnableFailedObservation {
  type: 'captions-enable-failed';
  platform: 'teams';
  signal: 'closed-caption';
  reason: 'more-button-unreachable' | 'menu-item-not-found' | 'error';
  attempts: number;
  detail?: string;
  tMs: number;
}

/**
 * Turn Teams live captions ON for the BOT's own session — ported from v0.10.6/v0.10.7
 * `services/vexa-bot/core/src/platforms/msteams/captions.ts` (byte-identical across those tags).
 *
 * Flow, both menu shapes the 0.10 bot met live:
 *   GUEST menu: More → "Captions" (a direct item)
 *   HOST menu:  More → "Language and speech" → "…live captions"
 * The renderer wrapper is checked afterwards, but its ABSENCE is not failure: Teams mounts it only
 * once somebody has spoken, so the authority on whether captions are live is the page-side
 * watcher's `captions-active`, not this function.
 *
 * NEVER throws to the caller and NEVER blocks the join: it is invoked fire-and-forget after the
 * capture path is already wired, an open menu is dismissed with Escape on any failure, and every
 * outcome is a log line.
 */
export async function enableTeamsLiveCaptions(page: Page, log: (m: string) => void = (m) => console.log(m)): Promise<TeamsCaptionEnableResult> {
  const WRAPPER = '[data-tid="closed-caption-renderer-wrapper"]';
  try {
    // The evaluate bodies below run IN THE BROWSER; this file type-checks against the Node lib, so
    // DOM globals are reached through globalThis exactly as the capture wiring does.
    if (await page.evaluate((sel) => !!(globalThis as any).document.querySelector(sel), WRAPPER)) {
      log('[bot] teams-captions: already enabled');
      return { outcome: 'already-on' };
    }
    // Step 1 — open the meeting toolbar's More menu (stable id first, aria-label fallbacks).
    try {
      await page.locator('#callingButtons-showMoreBtn, button[aria-label="More"], button[aria-label="More options"]')
        .first().click({ timeout: 8000 });
    } catch (e) {
      await page.keyboard.press('Escape').catch(() => { /* best-effort */ });
      return { outcome: 'failed', reason: 'more-button-unreachable', detail: String(e).slice(0, 200) };
    }
    await page.waitForTimeout(1000);

    // Step 2 — guest path (a direct "Captions" item) then host path (the submenu).
    const opened = await page.evaluate(() => {
      const doc = (globalThis as any).document;
      const items: any[] = Array.prototype.slice
        .call(doc.querySelectorAll('[role="menuitem"], [role="menuitemcheckbox"], [role="menuitemradio"]'))
        .filter((el: any) => el.offsetParent !== null);
      for (const el of items) {
        const text = (el.textContent || '').trim().toLowerCase();
        if (text === 'captions' || text === 'show live captions' || text === 'turn on live captions') {
          el.click();
          return { clicked: (el.textContent || '').trim(), path: 'direct' as const, available: '' };
        }
      }
      for (const el of items) {
        const text = (el.textContent || '').toLowerCase();
        if (text.includes('language') && text.includes('speech')) {
          el.click();
          return { clicked: (el.textContent || '').trim(), path: 'submenu' as const, available: '' };
        }
      }
      return { clicked: null, path: 'none' as const, available: items.map((el: any) => (el.textContent || '').trim().slice(0, 40)).join(' | ') };
    });
    if (!opened.clicked) {
      // The visible menu is carried out verbatim (bounded): when the client renames the item, this
      // line is what tells us the new name instead of another blind live run.
      await page.keyboard.press('Escape').catch(() => { /* best-effort */ });
      return { outcome: 'failed', reason: 'menu-item-not-found', detail: opened.available.slice(0, 300) };
    }
    log(`[bot] teams-captions: clicked "${opened.clicked}" (${opened.path})`);
    await page.waitForTimeout(1000);

    if (opened.path === 'submenu') {
      const sub = await page.evaluate(() => {
        const doc = (globalThis as any).document;
        const items: any[] = Array.prototype.slice
          .call(doc.querySelectorAll('[role="menuitem"], [role="menuitemcheckbox"], [role="menuitemradio"]'));
        for (const el of items) {
          if ((el.textContent || '').toLowerCase().includes('live captions') && el.offsetParent) {
            el.click();
            return (el.textContent || '').trim();
          }
        }
        return null;
      });
      log(sub ? `[bot] teams-captions: clicked submenu "${sub}"` : '[bot] teams-captions: live-captions item not in the submenu');
      await page.waitForTimeout(1500);
    }

    const on = await page.evaluate((sel) => !!(globalThis as any).document.querySelector(sel), WRAPPER);
    // The wrapper mounts only once somebody speaks, so "not yet" is not failure — the page-side
    // watcher reports captions-active the moment it appears, and IT is the authority.
    log(on
      ? '[bot] teams-captions: enabled (renderer wrapper present)'
      : '[bot] teams-captions: menu clicked, renderer wrapper not present yet — the watcher will report it');
    return { outcome: 'clicked' };
  } catch (e) {
    await page.keyboard.press('Escape').catch(() => { /* best-effort */ });
    return { outcome: 'failed', reason: 'error', detail: String(e).slice(0, 200) };
  }
}

/**
 * Run the enable flow at join with a short retry, then report. The retry exists because the Teams
 * toolbar is not present the instant the bot lands (the meeting UI settles over a few seconds) —
 * but it is BOUNDED and asynchronous, so a meeting whose tenant blocks captions costs us a few
 * seconds of background clicking and nothing else.
 *
 * A failure is a typed `captions-enable-failed` OBSERVATION on the same log stream as the
 * page-side caption observations — never an exception, never a lifecycle failure. The DOM
 * voice-level watcher is running in parallel throughout and is entirely unaffected by any of this.
 */
export async function runTeamsCaptionEnable(
  page: Page,
  log: (m: string) => void = (m) => console.log(m),
  attempts: number = TEAMS_ENABLE_CAPTIONS_ATTEMPTS,
  waitBetweenMs = 5000,
  /** Tee the typed failure into the fixture as well as the log. Optional: the enable flow must
   *  work identically for a bot that is not taping. */
  onObservation?: (source: string, obs: unknown, tMs?: number) => void,
): Promise<TeamsCaptionEnableResult> {
  let last: TeamsCaptionEnableResult = { outcome: 'failed', reason: 'error', detail: 'not attempted' };
  for (let i = 1; i <= attempts; i++) {
    last = await enableTeamsLiveCaptions(page, log).catch((e): TeamsCaptionEnableResult =>
      ({ outcome: 'failed', reason: 'error', detail: String(e).slice(0, 200) }));
    if (last.outcome !== 'failed') {
      log(`[bot] teams-captions: enable ${last.outcome} on attempt ${i}/${attempts}`);
      return last;
    }
    log(`[bot] teams-captions: enable attempt ${i}/${attempts} failed (${last.reason}) — ${last.detail ?? ''}`);
    if (i < attempts) await page.waitForTimeout(waitBetweenMs).catch(() => { /* page may be closing */ });
  }
  const observation: TeamsCaptionsEnableFailedObservation = {
    type: 'captions-enable-failed',
    platform: 'teams',
    signal: 'closed-caption',
    reason: last.reason ?? 'error',
    attempts,
    detail: last.detail,
    tMs: Date.now(),
  };
  // Same line shape as the page-side caption observations, so the CC lane reads as one stream —
  // and into the fixture beside them, so a tape says whether captions were off because the tenant
  // blocks them or because our menu path rotted.
  log(`[TeamsCaptions] observation ${JSON.stringify(observation)}`);
  try { onObservation?.('teams-captions', observation, observation.tMs); } catch { /* never breaks the join */ }
  log('[bot] teams-captions: could not switch captions on — continuing on the voice-level-outline '
    + 'watcher alone (the join and the transcript are unaffected)');
  return last;
}
