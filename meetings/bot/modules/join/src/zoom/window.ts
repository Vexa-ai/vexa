import { Page } from "playwright";
import { log } from "../_host";
import {
  zoomCookieBannerSelectors,
  zoomChatSelectors,
  zoomHarmlessWindowTexts,
  zoomMeetingEndedModalSelector,
  zoomNotInCallTitle,
  zoomWindowSelectors,
} from "./selectors";

/** What stands over the Zoom page. */
export interface ZoomWindow {
  /** Zoom's own window that says the bot is not in the call (zoomNotInCallTitle). */
  notInCall: boolean;
  /** The kind of each window that the bot does not know, in the bot's own words: its selectors that matched, and the number
   *  of buttons. The windows Zoom shows over a running call (zoomHarmlessWindowTexts), the cookie banner and the microphone
   *  dialog are known. */
  unknown: string[];
}

/** The longest that one read of the page may take. */
const READ_MS = 1000;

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
  { notInCall: boolean; unknown: Array<{ matched: number[]; buttons: number }> } {
  const shown = [...document.querySelectorAll<HTMLElement>(windows.join(', '))].filter((el) => {
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0 && getComputedStyle(el).visibility !== 'hidden' && !el.closest(chat);
  });
  if (shown.some((el) => el.matches(title)
    && (el.innerText || '').replace(/\s+/g, ' ').trim().toLowerCase().startsWith(notInCall))) return { notInCall: true, unknown: [] };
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
  return { notInCall: false, unknown };
}

/** Never fails, and takes READ_MS at most: a page that does not answer has nothing over it. */
export async function readZoomWindow(page: Page): Promise<ZoomWindow> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const read = await Promise.race([
      page.evaluate(findZoomWindow, zoomWindowQuery),
      new Promise<null>((done) => { timer = setTimeout(() => done(null), READ_MS); }),
    ]);
    return {
      notInCall: read?.notInCall === true,
      unknown: (read?.unknown ?? []).map(({ matched, buttons }) =>
        `${matched.map((i) => zoomWindowQuery.windows[i]).join(' ')}, ${Number(buttons)} button(s)`),
    };
  } catch {
    return { notInCall: false, unknown: [] };
  } finally {
    clearTimeout(timer);
  }
}

/** The kinds already named on each page, which is one call. */
const named = new WeakMap<Page, Set<string>>();

/** Say in the log which unknown windows stand over the call, each kind once in a call. Nothing else follows from them. */
export function logUnknownWindows(page: Page, { unknown }: ZoomWindow): void {
  const known = named.get(page) ?? new Set<string>();
  named.set(page, known);
  for (const kind of unknown) {
    if (known.has(kind)) continue;
    known.add(kind);
    log(`[Zoom Web] A window that the bot does not know stands over the call (${kind})`);
  }
}
