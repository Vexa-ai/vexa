/**
 * The Zoom removal watch: what it takes as the bot's removal, and what it must not.
 *
 * A stand-in page on the test clock answers the watch's reads; no browser, no live meeting.
 *
 * Run: npx tsx src/zoom/tests/removal.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { startZoomRemovalMonitor } from '../removal';
import { zoomLeaveButtonSelector, zoomMeetingEndedModalSelector } from '../selectors';

const out = console.log;
console.log = () => {};
let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail = '') {
  if (ok) { out(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { out(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

interface Element {
  visible: () => boolean;
  /** The element's text, or a function that answers textContent's options. */
  text?: (o?: { timeout?: number }) => Promise<string | null>;
  click?: (o?: { timeout?: number }) => Promise<void>;
}
interface World {
  url: string;
  title?: string;
  elements?: Record<string, Element>;
}

/** A page whose elements are looked up by their exact selector; any other selector is not on the page. */
function pageOf(w: World): any {
  const absent: Element = { visible: () => false };
  const node = (sel: string): any => {
    const el = () => w.elements?.[sel] ?? absent;
    return {
      first: () => node(sel),
      isVisible: async () => el().visible(),
      textContent: async (o?: { timeout?: number }) => (el().text ? el().text!(o) : null),
      click: async (o?: { timeout?: number }) => { await el().click?.(o); },
    };
  };
  const page: any = {
    url: () => w.url, title: async () => w.title ?? 'Zoom Meeting',
    on: () => {}, off: () => {}, isClosed: () => false,
    locator: node,
    evaluate: async () => null,
  };
  page.mainFrame = () => page;
  return page;
}

/** When, after its start, the watch said the bot was removed, or null within `forMs`. */
async function removedAfter(page: any, forMs = 90_000): Promise<number | null> {
  const t = Date.now();
  let at: number | null = null;
  const stop = startZoomRemovalMonitor(page, () => { at ??= Date.now() - t; });
  while (at === null && Date.now() - t < forMs) await sleep(250);
  stop();
  return at;
}

/** Playwright's own wait for an element's text when no time limit is given. */
const PLAYWRIGHT_DEFAULT_MS = 30_000;
/** A text read that never answers: it fails when its time limit runs out, as Playwright's does. */
const stalledText = (o?: { timeout?: number }) =>
  new Promise<string>((_, reject) => setTimeout(() => reject(new Error('Timeout exceeded')), o?.timeout ?? PLAYWRIGHT_DEFAULT_MS));

const noLeaveButton = (url: string) => pageOf({ url, elements: { [zoomLeaveButtonSelector]: { visible: () => false } } });

(async () => {
  out('\n=== Zoom removal watch ===');

  // A meeting on Zoom's government cloud is joined on www.zoomgov.com. The Leave button may be hidden for a
  // while (a panel, a full-screen share), which alone is no removal.
  check('a meeting page on zoomgov.com without its Leave button is not a removal',
    (await removedAfter(noLeaveButton('https://www.zoomgov.com/wc/70000000001/meeting'))) === null);
  check('a meeting page on zoom.us without its Leave button is not a removal',
    (await removedAfter(noLeaveButton('https://app.zoom.us/wc/70000000001/meeting'))) === null);
  check('a page off Zoom without the Leave button is a removal',
    (await removedAfter(noLeaveButton('https://elsewhere.example/'))) !== null);

  // A modal with the end modal's title class shows (Zoom uses it for other notices too) and its text cannot be read.
  check('an end modal whose text cannot be read is not a removal',
    (await removedAfter(pageOf({ url: 'https://app.zoom.us/wc/70000000001/meeting', elements: {
      [zoomLeaveButtonSelector]: { visible: () => true },
      [zoomMeetingEndedModalSelector]: { visible: () => true, text: stalledText },
    } }))) === null);
  check('an end modal that says the host ended the meeting is a removal',
    (await removedAfter(pageOf({ url: 'https://app.zoom.us/wc/70000000001/meeting', elements: {
      [zoomLeaveButtonSelector]: { visible: () => true },
      [zoomMeetingEndedModalSelector]: { visible: () => true, text: async () => 'This meeting has been ended by host' },
    } }))) !== null);

  out(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})();
