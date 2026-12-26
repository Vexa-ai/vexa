/**
 * What the Zoom web client shows between navigation and the guest name field.
 *
 * `app.zoom.us/wc/<id>/join?pwd=…` first renders a "Joining Meeting..." shell, then replaces itself
 * client-side with `…/join?wpk=…`. What lives at the `?wpk=` URL is one of:
 *
 *   - the pre-join form (React `#input-for-name`, classic `#inputname`) — the bot types its name;
 *   - the "Error - Zoom" page ("This meeting link is invalid (3,001)") — served for a link that leads to no
 *     meeting and for a meeting whose host has not started it, so it does not say which;
 *   - a self-refreshing HOLD page on Zoom's marketing chrome (OneTrust banner, title "<topic> - Zoom"):
 *     `<div id="prompt"><h4>The host has another meeting in progress</h4> … <p class="msg-reload">The
 *     page will refresh in 5 seconds, or <a id="refresh">reload the page</a> now.</p></div>`. Zoom
 *     serves it while the host's account is in a different meeting; the page reloads itself every
 *     ~5 s and turns into the pre-join once that meeting ends;
 *   - a sign-in page — the host admits only authenticated users;
 *   - the anti-bot wall, which offers to sign in as well (selectors.ts, zoomBotBlockTexts);
 *   - an app-only page ("Join from Zoom Workplace app", "Download Now", no browser link): no web client
 *     may enter, which is how Zoom treats an end-to-end encrypted meeting.
 *
 * The join reads the page with `readZoomPreJoinSnapshot` (in the browser) and decides with the pure
 * `classifyZoomPreJoin`, over and over until the page settles, so a page that redirects or reloads
 * itself is read again after every navigation instead of once before it.
 */
import type { Page } from "playwright";
import {
  zoomNameInputSelector,
  zoomSelfRefreshingHoldSelector,
  zoomHoldHeadlineSelector,
  zoomAuthRequiredTexts,
  zoomBotBlockTexts,
  zoomSignInToJoinText,
  zoomInvalidMeetingTitle,
  zoomAppOnlyTexts,
  zoomBrowserJoinTexts,
  zoomJoinButtonSelector,
  zoomPasscodeInputSelector,
  zoomCaptchaSelector,
} from "./selectors";
import { isZoomHost } from "./hosts";
import { redactMeetingUrl } from "../shared/url-redaction";

/** A reading of the page, taken in the browser. Plain data, so the classification is testable. */
export interface ZoomPreJoinSnapshot {
  url: string;
  title: string;
  /** A name field (React or classic client) is rendered with a box. */
  nameField: boolean;
  /** The self-refreshing hold page is shown; its headline ("" when it has none). */
  hold: { headline: string } | null;
  /** The visible text, whitespace-collapsed, at most 2,000 characters. */
  text: string;
}

export type ZoomPreJoinState =
  | { kind: "name_field" }
  /** Zoom's error page: a wrong link, or a meeting not started yet. */
  | { kind: "error_page" }
  | { kind: "hold"; headline: string }
  | { kind: "auth_required" }
  /** The anti-bot wall, shown before the form. */
  | { kind: "bot_wall" }
  | { kind: "app_only" }
  /** None of the above yet: a redirect or a render is still in flight. */
  | { kind: "pending" };

export interface ZoomPreJoinSelectors {
  name: string;
  hold: string;
  headline: string;
}

export const ZOOM_PREJOIN_SELECTORS: ZoomPreJoinSelectors = {
  name: zoomNameInputSelector,
  hold: zoomSelfRefreshingHoldSelector,
  headline: zoomHoldHeadlineSelector,
};

/**
 * Read the page. Runs inside the browser (`page.evaluate`) and in tests against a jsdom document, so
 * it is one self-contained function over `document` and its argument.
 */
export function snapshotZoomPreJoin(sel: ZoomPreJoinSelectors): ZoomPreJoinSnapshot {
  const name = document.querySelector(sel.name) as HTMLInputElement | null;
  // Rendered = not a hidden input and no ancestor hides it (the same answer in a browser and in jsdom,
  // which lays nothing out).
  let shown = !!name && name.type !== "hidden";
  for (let el: Element | null = name; shown && el; el = el.parentElement) {
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden" || (el as HTMLElement).hidden) shown = false;
  }
  const holdEl = document.querySelector(sel.hold);
  const headlineEl = holdEl ? document.querySelector(sel.headline) : null;
  const body = document.body as HTMLElement | null;
  const text = ((body && (body.innerText || body.textContent)) || "").replace(/\s+/g, " ").trim();
  return {
    url: location.href,
    title: document.title || "",
    nameField: shown,
    hold: holdEl ? { headline: ((headlineEl && headlineEl.textContent) || "").replace(/\s+/g, " ").trim() } : null,
    text: text.slice(0, 2000),
  };
}

/** Read the page; a navigation in flight (the context was torn down mid-read) reads as `null`. */
export async function readZoomPreJoinSnapshot(page: Page): Promise<ZoomPreJoinSnapshot | null> {
  try {
    return await page.evaluate(snapshotZoomPreJoin, ZOOM_PREJOIN_SELECTORS);
  } catch {
    return null;
  }
}

/** What the pre-join form still holds back. No text of the page and nothing typed: lengths and yes or no only. */
export interface ZoomJoinForm {
  /** The Join button: not on the page, there but not pressable, or ready. */
  join: "absent" | "disabled" | "ready";
  /** Characters in the name field; null when the page has none. */
  nameLength: number | null;
  passcode: "absent" | "empty" | "filled";
  captcha: boolean;
  /** What lies over the name field: tag, id, role and classes, never its words. Null when nothing was seen there. */
  coveredBy: string | null;
  /** The page says that bots are not allowed, or asks to sign in. That is an answer to the bot: nothing is closed or typed then. */
  refused: boolean;
}

export const ZOOM_JOIN_FORM_SELECTORS = {
  join: zoomJoinButtonSelector,
  name: zoomNameInputSelector,
  passcode: zoomPasscodeInputSelector,
  captcha: zoomCaptchaSelector,
  refusals: [...zoomBotBlockTexts, zoomSignInToJoinText].map((t) => t.toLowerCase()),
};

/** Read the form. Self-contained, for the same reason as `snapshotZoomPreJoin`. */
export function snapshotZoomJoinForm(sel: typeof ZOOM_JOIN_FORM_SELECTORS): ZoomJoinForm {
  // For each selector, the first element that nothing hides.
  const [join, name, passcode, captcha] = [sel.join, sel.name, sel.passcode, sel.captcha].map((s) =>
    Array.from(document.querySelectorAll(s)).find((found) => {
      for (let el: Element | null = found; el; el = el.parentElement) {
        const cs = getComputedStyle(el);
        if (cs.display === "none" || cs.visibility === "hidden" || (el as HTMLElement).hidden) return false;
      }
      return true;
    }));
  // The whole text: a dialog may stand last on the page.
  const text = (document.body?.innerText ?? document.body?.textContent ?? "").toLowerCase();
  const box = name?.getBoundingClientRect();
  const top = box && box.width ? document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2) : null;
  // The field itself, a box around it and its own label are no cover.
  const cover = !name || !top || top.contains(name) || name.contains(top) || top.closest("label")?.contains(name)
    || (name.id && top.closest("label")?.htmlFor === name.id) ? null : top;
  return {
    join: !join ? "absent" : (join as HTMLButtonElement).disabled || join.classList.contains("disabled") ? "disabled" : "ready",
    nameLength: name ? (name as HTMLInputElement).value.length : null,
    passcode: !passcode ? "absent" : (passcode as HTMLInputElement).value ? "filled" : "empty",
    captcha: !!captcha,
    coveredBy: cover && [cover.tagName.toLowerCase(), cover.id && `#${cover.id}`, cover.getAttribute("role") && `[${cover.getAttribute("role")}]`,
      ...Array.from(cover.classList, (c) => `.${c}`)].filter(Boolean).join("").slice(0, 120),
    refused: sel.refusals.some((t) => text.includes(t)),
  };
}

/**
 * Press the close button of what lies over the name field. Says whether there was one. Self-contained, like the readers.
 * Only a button that closes: nothing is accepted or agreed to here. The caller first makes sure that the page does not
 * refuse the bot (`refused`, `captcha`).
 */
export function pressCloseOverZoomName(nameSelector: string): boolean {
  const name = document.querySelector(nameSelector);
  const box = name?.getBoundingClientRect();
  let cover = box ? document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2) : null;
  if (!name || !cover || cover.contains(name) || name.contains(cover)) return false;
  // From the inside out, so that the nearest close button is the one pressed.
  for (; cover && !cover.contains(name); cover = cover.parentElement) {
    const close = Array.from(cover.querySelectorAll('button, [role="button"]')).find((b) =>
      /^(close|dismiss|not now|skip|×|✕)$/i.test((b.getAttribute("aria-label") || b.textContent || "").trim()));
    if (close) { (close as HTMLElement).click(); return true; }
  }
  return false;
}

/** Read the form; `null` while the page cannot be read. */
export async function readZoomJoinForm(page: Page): Promise<ZoomJoinForm | null> {
  try {
    return await page.evaluate(snapshotZoomJoinForm, ZOOM_JOIN_FORM_SELECTORS);
  } catch {
    return null;
  }
}

export function describeZoomJoinForm(f: ZoomJoinForm): string {
  return `join=${f.join} name=${f.nameLength === null ? "absent" : `${f.nameLength} characters`} passcode=${f.passcode} captcha=${f.captcha ? "shown" : "not shown"} covered by ${f.coveredBy ?? "nothing"}`;
}

/** Decide what the page is. The name field wins: everything else is a reason it is not there yet. */
export function classifyZoomPreJoin(s: ZoomPreJoinSnapshot | null): ZoomPreJoinState {
  if (!s) return { kind: "pending" };
  if (s.nameField) return { kind: "name_field" };
  if (s.title.toLowerCase() === zoomInvalidMeetingTitle.toLowerCase()) return { kind: "error_page" };
  if (s.hold) return { kind: "hold", headline: s.hold.headline };
  const text = s.text.toLowerCase();
  // Before the sign-in words: the anti-bot wall offers "Sign in to join" as well.
  if (zoomBotBlockTexts.some((t) => text.includes(t.toLowerCase()))) return { kind: "bot_wall" };
  if (zoomAuthRequiredTexts.some((t) => text.includes(t))) return { kind: "auth_required" };
  if (zoomAppOnlyTexts.every((t) => text.includes(t)) && !zoomBrowserJoinTexts.some((t) => text.includes(t))) {
    return { kind: "app_only" };
  }
  return { kind: "pending" };
}

/**
 * Zoom's own sign-in page. A bot that joins with a saved Zoom account is sent here only when Zoom no
 * longer accepts that session. Zoom hosts only: an organisation's portal can have /login in its path.
 */
export function isZoomSignInPage(s: ZoomPreJoinSnapshot | null): boolean {
  if (!s) return false;
  try {
    const { hostname, pathname } = new URL(s.url);
    return isZoomHost(hostname) && /^\/(signin|login)(\/|$)/i.test(pathname);
  } catch {
    return false;
  }
}

/** The evidence a typed pre-join failure carries: where the page was and what it said. */
export function describeZoomPreJoin(s: ZoomPreJoinSnapshot | null): string {
  if (!s) return "page=unreadable (navigation in flight)";
  let where = redactMeetingUrl(s.url);
  try {
    const u = new URL(s.url);
    where = `${u.origin}${u.pathname}${u.searchParams.has("wpk") ? " (after the ?wpk= redirect)" : ""}`;
  } catch { /* keep the raw string */ }
  return `url=${where} title=${JSON.stringify(s.title)} text=${JSON.stringify(s.text.slice(0, 200))}`;
}
