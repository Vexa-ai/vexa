import { Page } from "playwright";
import {
  zoomChatSelectors,
  zoomHarmlessWindowTexts,
  zoomMeetingEndedModalSelector,
  zoomNotInCallTitle,
  zoomWindowSelectors,
} from "./selectors";

/**
 * What stands over the Zoom page:
 *   not_in_call — Zoom's own window that says the bot is not in the call (zoomNotInCallTitle).
 *   unknown     — a window whose words the bot does not know.
 *   none        — nothing, or only windows that Zoom shows over a running call.
 */
export type ZoomWindow = 'not_in_call' | 'unknown' | 'none';

/** What the page itself is asked. */
export const zoomWindowQuery = {
  title: zoomMeetingEndedModalSelector,
  notInCall: zoomNotInCallTitle,
  windows: [...zoomWindowSelectors, zoomMeetingEndedModalSelector].join(', '),
  harmless: zoomHarmlessWindowTexts,
  chat: zoomChatSelectors.join(', '),
};

/**
 * Runs in the page, so it leans on nothing outside itself and names no inner function. The window that says "not in the
 * call" is known by its title alone: what people write or call themselves elsewhere on the page can never look like it.
 */
export function findZoomWindow({ title, notInCall, windows, harmless, chat }: typeof zoomWindowQuery): ZoomWindow {
  const shown = [...document.querySelectorAll<HTMLElement>(windows)].filter((el) => {
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0 && getComputedStyle(el).visibility !== 'hidden' && !el.closest(chat);
  });
  if (shown.some((el) => el.matches(title)
    && (el.innerText || '').replace(/\s+/g, ' ').trim().toLowerCase().startsWith(notInCall))) return 'not_in_call';
  // A window inside another is one window: its words are read together.
  return shown.filter((el) => !shown.some((outer) => outer !== el && outer.contains(el))).some((el) => {
    const text = (el.innerText || '').replace(/\s+/g, ' ').toLowerCase();
    return !harmless.some((known) => text.includes(known));
  }) ? 'unknown' : 'none';
}

export function readZoomWindow(page: Page): Promise<ZoomWindow> {
  return page.evaluate(findZoomWindow, zoomWindowQuery);
}
