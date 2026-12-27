import { Page } from "playwright";
import {
  zoomCookieBannerSelectors,
  zoomChatSelectors,
  zoomHarmlessWindowTexts,
  zoomMeetingEndedModalSelector,
  zoomNotInCallTitle,
  zoomWindowSelectors,
} from "./selectors";

/**
 * What stands over the Zoom page:
 *   not_in_call — Zoom's own window that says the bot is not in the call (zoomNotInCallTitle).
 *   unknown     — a window that the bot does not know.
 *   none        — nothing, or only what is no sign against the call: the windows Zoom shows over a running call
 *                 (zoomHarmlessWindowTexts), the cookie banner and the microphone dialog.
 */
export interface ZoomWindow {
  state: 'not_in_call' | 'unknown' | 'none';
  /** The kind of each unknown window, in the bot's own words: its selectors that matched, and the number of buttons. */
  unknown: string[];
}

/** What the page itself is asked. */
export const zoomWindowQuery = {
  title: zoomMeetingEndedModalSelector,
  notInCall: zoomNotInCallTitle,
  windows: [...zoomWindowSelectors, zoomMeetingEndedModalSelector],
  harmless: zoomHarmlessWindowTexts,
  cookieBanner: zoomCookieBannerSelectors.join(', '),
  chat: zoomChatSelectors.join(', '),
};

/**
 * Runs in the page, so it leans on nothing outside itself and names no inner function. The window that says "not in the
 * call" is known by its title alone: what people write or call themselves elsewhere on the page can never look like it.
 * Of an unknown window it gives back numbers only: the places of the selectors that matched, and how many buttons.
 */
export function findZoomWindow({ title, notInCall, windows, harmless, cookieBanner, chat }: typeof zoomWindowQuery):
  { state: ZoomWindow['state']; unknown: Array<{ matched: number[]; buttons: number }> } {
  const shown = [...document.querySelectorAll<HTMLElement>(windows.join(', '))].filter((el) => {
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0 && getComputedStyle(el).visibility !== 'hidden' && !el.closest(chat);
  });
  if (shown.some((el) => el.matches(title)
    && (el.innerText || '').replace(/\s+/g, ' ').trim().toLowerCase().startsWith(notInCall))) return { state: 'not_in_call', unknown: [] };
  // A window inside another is one window: its words are read together.
  const unknown = shown.filter((el) => !shown.some((outer) => outer !== el && outer.contains(el))).filter((el) => {
    const text = (el.innerText || '').replace(/\s+/g, ' ').toLowerCase();
    return !harmless.some((known) => text.includes(known))
      && !el.querySelector(cookieBanner)
      // The microphone dialog, as join.ts knows it: by its "Allow" button.
      && ![...el.querySelectorAll('button')].some((b) => (b.innerText || '').trim().toLowerCase().startsWith('allow'));
  }).map((el) => ({
    matched: windows.flatMap((selector, i) => (el.matches(selector) ? [i] : [])),
    buttons: el.querySelectorAll('button, [role="button"]').length,
  }));
  return { state: unknown.length ? 'unknown' : 'none', unknown };
}

export async function readZoomWindow(page: Page): Promise<ZoomWindow> {
  const read = await page.evaluate(findZoomWindow, zoomWindowQuery);
  return {
    state: read?.state ?? 'none',
    unknown: (read?.unknown ?? []).map(({ matched, buttons }) =>
      `${matched.map((i) => zoomWindowQuery.windows[i]).join(' ')}, ${Number(buttons)} button(s)`),
  };
}
