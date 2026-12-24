/**
 * Find the lobby's join button without knowing the language: the one visible, enabled button with a
 * text label and no icon.
 *
 * Diagnostic only. Its uniqueness rule guards against an ambiguous pick, not against a unique wrong
 * one, so the join flow uses it to record what the lobby showed and never clicks what it returns.
 */
import { Page, ElementHandle } from "playwright";
import { googleLobbyIconGlyphSelectors, googleLobbyCtaMaxLabelChars } from "./selectors";

/** Origin tag for the structural scan. DIAGNOSTIC-ONLY: the scan never clicks or
 *  returns a handle to the join flow (#856/#917). It is retained
 *  purely to (a) record candidate labels for the failure diagnostic and (b) emit
 *  a telemetry line when it WOULD have uniquely resolved a lobby the selectors
 *  could not — the evidence a future re-promotion would need. */
export const STRUCTURAL_CTA_ORIGIN = "structural:lobby-primary-cta";

/** Result of the browser-context lobby scan. `el` is non-null ONLY when exactly
 *  one candidate passed — see findLobbyPrimaryCta. `labels` is every candidate's
 *  visible text, kept for the failure diagnostic. */
export interface LobbyCtaScan { el: Element | null; labels: string[] }
export interface LobbyCtaScanOptions { iconGlyphSelector: string; maxLabelChars: number }

/**
 * Locale-agnostic primary-CTA scan for the Google Meet lobby.
 *
 * RUNS IN BROWSER CONTEXT (page.evaluateHandle serializes this function's
 * source), so it is self-contained by construction: it closes over nothing,
 * reads only its argument and `document`, and uses plain CSS. That also makes it
 * directly executable against a jsdom document, which is how lobby-cta-scan.test.ts
 * pins it against a real DOM rather than a mock.
 *
 * The discriminator is positive and structural, never textual: the lobby's
 * primary CTA is the one visible, enabled <button> that carries a real text
 * label and no icon glyph. Everything else in the lobby is an icon affordance
 * (mic / camera / 3-dot menu) or pairs an icon with its text ("cast this
 * meeting", "use a phone for audio"), so `iconGlyphSelector` removes them
 * without knowing a single word of the UI language.
 *
 * WHY IT CANNOT MIS-CLICK: it returns an element ONLY when exactly one button in
 * the document passes. A second text-labelled button — a consent dialog, a
 * "cancel", an unrecognized icon rendering as ligature text — makes the result
 * ambiguous, and an ambiguous result resolves nothing and clicks nothing. The
 * caller then fails loud with every candidate label recorded. Over-inclusion
 * degrades to a diagnosable timeout; it never degrades to the wrong control.
 */
export function findLobbyPrimaryCta(opts: LobbyCtaScanOptions): LobbyCtaScan {
  const labels: string[] = [];
  const candidates: Element[] = [];
  const buttons = document.querySelectorAll("button");
  for (let i = 0; i < buttons.length; i++) {
    const btn = buttons[i] as HTMLButtonElement;
    if (btn.disabled || btn.getAttribute("aria-disabled") === "true") continue;
    if (btn.closest("[hidden]") !== null) continue;
    const rect = btn.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) continue;
    const style = btn.ownerDocument.defaultView.getComputedStyle(btn);
    if (style.visibility === "hidden" || style.display === "none" || style.opacity === "0") continue;
    // Icon affordance, in any language.
    if (btn.querySelector(opts.iconGlyphSelector) !== null) continue;
    const text = (btn.textContent || "").replace(/\s+/g, " ").trim();
    if (text.length === 0 || text.length > opts.maxLabelChars) continue;
    // A Material ligature that escaped the icon filter ("mic_off", "more_vert")
    // is not a label: no natural-language CTA contains an underscore.
    if (text.indexOf("_") >= 0) continue;
    // Must contain an actual letter — a glyph/number-only button is not a CTA.
    if (!/\p{L}/u.test(text)) continue;
    labels.push(text);
    candidates.push(btn);
  }
  return { el: candidates.length === 1 ? candidates[0] : null, labels: labels };
}

/** Run findLobbyPrimaryCta in the page and lift the winner into an ElementHandle. */
export async function scanLobbyPrimaryCta(
  page: Page
): Promise<{ handle: ElementHandle<Element> | null; labels: string[] }> {
  const opts: LobbyCtaScanOptions = {
    iconGlyphSelector: googleLobbyIconGlyphSelectors.join(", "),
    maxLabelChars: googleLobbyCtaMaxLabelChars,
  };
  let scan: any = null;
  try {
    scan = await page.evaluateHandle(findLobbyPrimaryCta, opts);
    const labels = (await (await scan.getProperty("labels")).jsonValue()) as string[];
    const handle = (await scan.getProperty("el")).asElement();
    return { handle: (handle as ElementHandle<Element>) || null, labels: labels || [] };
  } catch {
    return { handle: null, labels: [] };
  } finally {
    if (scan) { try { await scan.dispose(); } catch { /* best-effort */ } }
  }
}
