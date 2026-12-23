/**
 * Wait for a lobby control by an ordered list of selectors, and say what was on the page when none
 * of them matched.
 *
 * A miss is loud: a screenshot, and an error that carries the page's language, its URL and the
 * visible button labels, because by the time anyone reads it the browser is gone.
 */
import { Page, ElementHandle } from "playwright";
import { log, joinPolicy } from "../_host";
import { checkpoint } from "../shared/checkpoint";
import { redactMeetingUrl } from "../shared/url-redaction";
import { scanLobbyPrimaryCta } from "./lobby-cta-scan";

/** The structural CTA scan runs every Nth poll — it is a full-document walk. */
const CTA_SCAN_EVERY_POLLS = 5;

/**
 * First VISIBLE selector in list order, or null. Order is authoritative: the
 * whole list is re-checked top-down on every poll, so the locale-agnostic entry
 * can never be beaten to the punch by a broader English fallback (or the
 * reverse). A per-selector parse/detach rejection never denies the rest their
 * turn.
 */
export async function firstVisibleSelector(
  page: Page,
  selectors: string[]
): Promise<{ handle: ElementHandle<Element>; selector: string } | null> {
  for (const sel of selectors) {
    try {
      const loc = page.locator(sel).first();
      if (!(await loc.isVisible())) continue;
      const handle = await loc.elementHandle({ timeout: 2000 });
      if (handle) return { handle: handle as ElementHandle<Element>, selector: sel };
    } catch { /* invalid selector or detached node — the next entry still gets its chance */ }
  }
  return null;
}

/**
 * Observed page context for a selector miss. Recorded INTO the thrown error so
 * the failure is diagnosable from `meeting.data.last_error` alone — the pods
 * that saw the lobby are long gone by the time anyone reads it (#846 A4).
 */
export async function observedPageContext(page: Page): Promise<string> {
  let url = "?";
  try { url = redactMeetingUrl(page.url()); } catch { /* best-effort */ }
  try {
    const ctx: any = await page.evaluate(() => ({
      lang: document.documentElement.getAttribute("lang") || "",
      nav: navigator.language || "",
    }));
    return `url=${url} html.lang=${ctx.lang || "?"} navigator.language=${ctx.nav || "?"}`;
  } catch {
    return `url=${url} html.lang=? navigator.language=?`;
  }
}

/**
 * Wait for the FIRST of an ordered selector list to become visible
 * (locale-agnostic selectors first, English text fallbacks last). Returns the
 * matched handle and the selector that won. On total failure: screenshot + LOUD
 * throw carrying the observed locale/URL. `guard` runs before every poll and
 * ends the wait by throwing (Meet refusing the join, refusal.ts).
 */
export async function waitForAnySelector(
  page: Page,
  selectors: string[],
  timeoutMs: number,
  label: string,
  guard?: () => Promise<void>,
  recordButtonsOnMiss = false
): Promise<{ handle: ElementHandle<Element>; selector: string }> {
  const started = Date.now();
  do {
    if (guard) await guard();
    const hit = await firstVisibleSelector(page, selectors);
    if (hit) {
      log(`Located ${label} via selector: ${hit.selector}`);
      return hit;
    }
    await page.waitForTimeout(joinPolicy().google_meet.selectorPollMs);
  } while (Date.now() - started < timeoutMs);

  // A miss is never blind: when asked, record the visible text-button labels (the same structural
  // scan the lobby CTA wait uses; button labels only, never page text).
  let labels: string[] | null = null;
  if (recordButtonsOnMiss) {
    try { labels = (await scanLobbyPrimaryCta(page)).labels; } catch { labels = null; }
  }
  throw new Error(await describeSelectorMiss(page, selectors, timeoutMs, label, labels));
}

/**
 * Resolve the Meet lobby's primary admission CTA by the ordered selector list.
 *
 * The structural scan (findLobbyPrimaryCta) still runs on its cadence, but it is
 * DIAGNOSTIC-ONLY (#856/#917): it NEVER returns a handle and the
 * join flow never clicks its element. Two reasons it was demoted from backstop to
 * diagnostic: (1) its uniqueness guard protects against ambiguity but not against
 * a unique-but-WRONG button, and it was only ever proven on fabricated jsdom
 * fixtures; (2) the real fix for the non-English lobby is #856 — the browser UI
 * locale is now pinned, so Meet renders English by construction and the exact
 * selectors above resolve it deterministically.
 *
 * What the scan is kept for: (a) its candidate labels feed the failure diagnostic
 * (so a total miss still records every visible text button), and (b) when it WOULD
 * have uniquely resolved a lobby that the selector list could not, it logs a
 * telemetry line — that is the only evidence a future re-promotion could stand on
 * (does a real non-English lobby exist where the scan uniquely wins?). It does not
 * shorten or lengthen the selector budget.
 */
export async function waitForLobbyCta(
  page: Page,
  selectors: string[],
  timeoutMs: number,
  label: string,
  guard?: () => Promise<void>
): Promise<{ handle: ElementHandle<Element>; selector: string }> {
  const started = Date.now();
  // The scan only starts once the lobby SPA has had time to finish rendering: a half-built lobby can
  // momentarily expose exactly one text button that is not the CTA (join_policy ctaScanGraceMs).
  const graceMs = Math.min(joinPolicy().google_meet.ctaScanGraceMs, Math.floor(timeoutMs / 3));
  let polls = 0;
  // null until the scan has actually run: "(none)" must mean "the lobby showed
  // no text-labelled button", never "the scan never got to look".
  let lastLabels: string[] | null = null;
  do {
    if (guard) await guard();
    const hit = await firstVisibleSelector(page, selectors);
    if (hit) {
      log(`Located ${label} via selector: ${hit.selector}`);
      return hit;
    }
    if (Date.now() - started >= graceMs && polls % CTA_SCAN_EVERY_POLLS === 0) {
      const scan = await scanLobbyPrimaryCta(page);
      lastLabels = scan.labels;
      // Diagnostic-only: the scan is NOT allowed to resolve the CTA. If it would
      // have uniquely picked a button the selector list has not matched this poll,
      // record that as telemetry — prod evidence for whether a real non-English
      // lobby exists where re-promoting the scan would help. We do NOT click it,
      // and we dispose the handle so nothing downstream can.
      if (scan.handle) {
        log(`structural scan candidate (diagnostic-only): "${scan.labels[0]}"`);
        try { await scan.handle.dispose(); } catch { /* best-effort */ }
      }
    }
    polls++;
    await page.waitForTimeout(joinPolicy().google_meet.selectorPollMs);
  } while (Date.now() - started < timeoutMs);

  throw new Error(await describeSelectorMiss(page, selectors, timeoutMs, label, lastLabels));
}

/**
 * Screenshot + compose the LOUD failure message for a total selector miss
 * (no-fallbacks.md — a missing control fails with a logged reason + screenshot,
 * never a silent skip). The message keeps its historical prefix verbatim (prod
 * monitoring greps it) and appends the observed locale/URL, plus the visible
 * text-button labels when a structural scan ran — the one datum that turns the
 * next occurrence into a one-look diagnosis.
 */
export async function describeSelectorMiss(
  page: Page,
  selectors: string[],
  timeoutMs: number,
  label: string,
  candidateLabels: string[] | null
): Promise<string> {
  await checkpoint(page, `${label.replace(/[^a-z0-9]+/gi, "-")}-not-found`);
  log(`${label} not found by any of ${selectors.length} selectors (tried: ${selectors.join(" | ")})`);
  const context = await observedPageContext(page);
  const seen = candidateLabels === null
    ? ""
    : `; visible text buttons: ${candidateLabels.length === 0 ? "(none)" : candidateLabels.map((t) => `"${t}"`).join(" | ")}`;
  return `Could not locate ${label} by any locale-agnostic or English selector after ${timeoutMs}ms (${context}${seen})`;
}
