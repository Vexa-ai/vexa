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
 * one (a shared video, a widget) answer for the meeting. The room password goes further: only to a
 * frame of the meeting's own host or of a known Jitsi host (`isMeetingFrame`), because any frame can
 * claim to be the app.
 */
const APP_SELECTORS = [
  ...jitsiPrejoinScreenSelectors,
  ...jitsiLobbyIndicators,
  ...jitsiHangupButtonSelectors,
  ...jitsiConferenceIndicators,
];

/** How long a frame may take to answer. Playwright waits without limit for a frame whose document
 *  has not loaded, which for an off-screen <iframe loading="lazy"> is forever. */
export const FRAME_ANSWER_MS = 1000;
/** Once the best possible answer is in, how long the other frames may still take to equal it. */
const TIE_MS = 50;

/** The page first, then its iframes. A frame has the same evaluate/locator surface as the page. */
export function framesOf(page: Page): Page[] {
  const children = (page.frames?.() ?? []).filter((f: Frame) => f !== page.mainFrame());
  return [page, ...(children as unknown as Page[])];
}

/** Frames that let a question time out and have not answered it yet. */
const silent = new WeakSet<object>();

/** Run `question` in the frame. Null when it does not answer in time, is detached or is navigating. */
export async function askFrame<A, T>(frame: Page, question: (arg: A) => T, arg: A): Promise<T | null> {
  const answer: Promise<T | null> = frame.evaluate(question as any, arg).then((v) => v as T, () => null);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<null>((done) => {
    timer = setTimeout(() => {
      silent.add(frame);
      void answer.then(() => silent.delete(frame));
      done(null);
    }, FRAME_ANSWER_MS);
  });
  try { return await Promise.race([answer, late]); } finally { clearTimeout(timer); }
}

/** The frame whose answer `rank` puts highest, or null when it ranks none above 0. All frames are
 *  asked at once, so slow ones do not add up, and one that is known to be silent is not waited for
 *  again until it answers. Equal ranks go to the first in page order. */
async function bestFrame<A, T>(
  frames: Page[], question: (arg: A) => T, arg: A, rank: (frame: Page, answer: T) => number, top: number,
): Promise<Page | null> {
  const asked = frames.filter((f) => !silent.has(f));
  if (!asked.length) return null;
  const ranks = new Map<Page, number>();
  await new Promise<void>((done) => {
    let waiting = asked.length;
    for (const frame of asked) {
      void askFrame(frame, question, arg).then((answer) => {
        const r = answer === null ? 0 : rank(frame, answer);
        ranks.set(frame, r);
        if (--waiting === 0) done();
        else if (r >= top) setTimeout(done, TIE_MS);
      });
    }
  });
  let best: Page | null = null;
  for (const frame of asked) if ((ranks.get(frame) ?? 0) > (best ? ranks.get(best)! : 0)) best = frame;
  return best;
}

// ── Whose frame it is ──

interface MeetingHosts { origins: Set<string>; hosts: string[] }
const meetingHosts = new WeakMap<object, MeetingHosts>();

const originOf = (url: string | undefined): string | null => {
  try {
    const { origin } = new URL(url ?? "");
    return origin === "null" ? null : origin;
  } catch { return null; }
};

/** Name the meeting's own host before navigation, and the Jitsi hosts the operator listed. */
export function setMeetingHosts(page: Page, meetingUrl: string, listed: readonly string[] = []): void {
  const own = originOf(meetingUrl);
  meetingHosts.set(page, { origins: new Set(own ? [own] : []), hosts: listed.map((h) => h.trim().toLowerCase()) });
}

/** The meeting's host may redirect to where the room is, at once or later: the address the page stands on is
 *  its own too. Read again before each password check. */
export function addLandedHost(page: Page): void {
  const landed = originOf(page.url?.());
  if (landed) meetingHosts.get(page)?.origins.add(landed);
}

/** True for a frame on the meeting's own host, on a public Jitsi host, or on one the operator listed. */
export function isMeetingFrame(page: Page, frame: Page): boolean {
  const origin = originOf(frame.url?.());
  if (!origin) return false;
  const known = meetingHosts.get(page);
  if (known ? known.origins.has(origin) : origin === originOf(page.url?.())) return true;
  const { protocol, hostname } = new URL(origin);
  return protocol === "https:" && (hostname === "meet.jit.si" || hostname === "8x8.vc" || hostname.endsWith(".8x8.vc")
    || !!known?.hosts.includes(hostname));
}

// ── Which frame it is ──

/** What a frame shows: the APP global, or jitsi's own screens for builds that strip it. */
const lookForJitsi = (sels: string[]): "app" | "screen" | "none" =>
  (globalThis as any).APP?.conference ? "app" : sels.some((s) => !!document.querySelector(s)) ? "screen" : "none";

const lastFound = new WeakMap<object, Page>();

/** The frame that holds the jitsi app, or null while none does. The APP global decides before the
 *  screens do, and the meeting's own frames before others. `meetingOnly` looks at no others. */
export async function findJitsiFrame(page: Page, opts: { meetingOnly?: boolean } = {}): Promise<Page | null> {
  const rank = (frame: Page, seen: "app" | "screen" | "none"): number =>
    seen === "none" ? 0 : (seen === "app" ? 3 : 1) + (isMeetingFrame(page, frame) ? 1 : 0);
  const [top, ...children] = framesOf(page).filter((f) => !opts.meetingOnly || f === page || isMeetingFrame(page, f));
  // A stock deployment needs no iframe asked.
  const own = silent.has(top) ? null : await askFrame(top, lookForJitsi, APP_SELECTORS);
  if (own === "app") { lastFound.set(page, top); return top; }
  const child = await bestFrame(children, lookForJitsi, APP_SELECTORS, (f, seen) => seen === "app" || own !== "screen" ? rank(f, seen) : 0, 4);
  const found = child ?? (own === "screen" ? top : null);
  if (found) lastFound.set(page, found);
  return found;
}

/** The frame to read and act on now: the app's, or the page itself while the app is not up. */
export async function jitsiFrame(page: Page): Promise<Page> {
  return await findJitsiFrame(page) ?? page;
}

/** True while `frame` is on the page but does not answer: it may still hold the app. */
export function isSilent(page: Page, frame: Page): boolean {
  return silent.has(frame) && framesOf(page).includes(frame);
}

/** The frame whose media, microphone button and chat belong to the conference, for the host's capture
 *  and controls. They stay with the frame they start in, so one that held the app and is only slow to
 *  answer is still it. A custom build that shows none of jitsi's marks is found by its media elements. */
export async function resolveConferenceFrame(page: Page): Promise<Page> {
  const found = await findJitsiFrame(page);
  if (found) return found;
  const last = lastFound.get(page);
  if (last && isSilent(page, last)) return last;
  return await bestFrame(framesOf(page), () => !!document.querySelector("audio, video"), null, (_f, has) => (has ? 1 : 0), 1)
    ?? page;
}
