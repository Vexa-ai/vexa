import { Frame, Page } from "playwright";
import {
  jitsiConferenceIndicators,
  jitsiHangupButtonSelectors,
  jitsiLobbyIndicators,
  jitsiPrejoinScreenSelectors,
} from "./selectors";

/**
 * Where the jitsi app lives. Stock and most self-hosted deployments render it in the page itself;
 * embeds (JaaS / 8x8.vc, Brave Talk) render all of it, prejoin to hangup, inside a cross-origin
 * <iframe> and the page around it holds no jitsi DOM.
 *
 * Every check and action goes to this ONE frame. Asking each frame in turn would let an unrelated
 * one (a shared video, a widget) answer for the meeting, or be typed the room password.
 */
const APP_SELECTORS = [
  ...jitsiPrejoinScreenSelectors,
  ...jitsiLobbyIndicators,
  ...jitsiHangupButtonSelectors,
  ...jitsiConferenceIndicators,
];

/** The page first, then its iframes. A frame has the same evaluate/locator surface as the page. */
export function framesOf(page: Page): Page[] {
  const children = (page.frames?.() ?? []).filter((f: Frame) => f !== page.mainFrame());
  return [page, ...(children as unknown as Page[])];
}

async function firstFrameWhere<A>(page: Page, probe: (arg: A) => boolean, arg: A): Promise<Page | null> {
  for (const frame of framesOf(page)) {
    // A frame that detached or is navigating cannot answer: ask the next one.
    if ((await frame.evaluate(probe as any, arg).catch(() => false)) === true) return frame;
  }
  return null;
}

/** The frame that holds the jitsi app, or null while none does. The APP global decides; builds that
 *  strip it are recognised by jitsi's own screens. */
export async function findJitsiFrame(page: Page): Promise<Page | null> {
  return await firstFrameWhere(page, () => !!(globalThis as any).APP?.conference, null)
    ?? await firstFrameWhere(page, (sels: string[]) => sels.some((s) => !!document.querySelector(s)), APP_SELECTORS);
}

/** The frame to read and act on now: the app's, or the page itself while the app is not up. */
export async function jitsiFrame(page: Page): Promise<Page> {
  return await findJitsiFrame(page) ?? page;
}

/** The frame whose media, microphone button and chat belong to the conference, for the host's capture
 *  and controls. A custom build that shows none of jitsi's marks is found by its media elements. */
export async function resolveConferenceFrame(page: Page): Promise<Page> {
  return await findJitsiFrame(page)
    ?? await firstFrameWhere(page, () => !!document.querySelector("audio, video"), null)
    ?? page;
}
