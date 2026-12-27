/**
 * L3 boundary: what stands over the Zoom page decides whether its Leave button means "in the call", in real headless
 * Chromium.
 *
 * Seen 2026-12-27: a meeting ended while the bot was in its waiting room. Zoom put its window "Joining Meeting Timeout or
 * Browser restriction" over a page with a Leave button; the bot reported itself in the call and stayed there. The page is
 * made (fixtures/README.md); the wait, the removal watch and their selectors are the real ones.
 *
 * Where headless Chromium cannot launch the test SKIPS LOUDLY with exit 0, like the other boundary tests.
 * Run: npx tsx src/zoom/tests/window.boundary.test.ts
 */
import * as fs from 'fs';
import * as path from 'path';
import { chromium, type Browser, type Page } from 'playwright';
import { waitForZoomMeetingAdmission, checkForZoomAdmissionSilent } from '../admission';
import { startZoomRemovalMonitor } from '../removal';
import { AdmissionError } from '../../shared/admission';
import { resetEscalation } from '../../shared/escalation';
import { setHooks, setJoinPolicy } from '../../_host';

const out = console.log;
console.log = () => {};
let failed = 0, passed = 0;
const check = (name: string, ok: boolean, detail = ''): void => {
  out(`  ${ok ? '✅' : '❌'} ${name}${ok || !detail ? '' : `  — ${detail}`}`);
  if (ok) passed++; else failed++;
};

const COVERED = fs.readFileSync(path.join(__dirname, 'fixtures', 'zoom-not-in-call-made.html'), 'utf8');
const WINDOW = /<div class="zm-modal"[\s\S]*?<\/div>\s*<\/div>\s*<\/div>/;
/** The page with another window, or none, in the window's place. */
const pageWith = (window: string): string => {
  if (!WINDOW.test(COVERED)) throw new Error('the made page has no window');
  return COVERED.replace(WINDOW, window);
};
const modal = (title: string, buttons = '') =>
  `<div class="zm-modal" role="dialog" style="position:fixed;top:200px;left:400px;width:480px;height:200px"><div class="zm-modal-body-title">${title}</div>${buttons}</div>`;
const LOBBY = '<main><div class="meeting-app" style="width:900px;height:600px">Please wait, the meeting host will let you in soon.</div></main>';

const POLL_MS = 100;
interface Ended { outcome: string; message: string; polls: number }
/** The real wait on `page`; `onPoll` changes the page before the n-th poll reads it. No case waits long enough to escalate. */
async function wait(page: Page, onPoll?: (n: number) => Promise<unknown>, timeoutMs = 20_000): Promise<Ended> {
  resetEscalation();
  let polls = 0;
  const watched = new Proxy(page, { get: (p, key) => {
    if (key === 'waitForTimeout') return async (ms: number) => { polls++; await onPoll?.(polls); await p.waitForTimeout(ms); };
    const v = (p as any)[key];
    return typeof v === 'function' ? v.bind(p) : v;
  } });
  try {
    await waitForZoomMeetingAdmission(watched, timeoutMs, { authenticated: true } as any);
    return { outcome: 'admitted', message: '', polls };
  } catch (e: any) {
    return { outcome: e instanceof AdmissionError ? e.outcome : 'error', message: String(e?.message), polls };
  }
}

async function main(): Promise<void> {
  let browser: Browser;
  try { browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] }); }
  catch (e) { out(`  ⚠️ SKIP headless Chromium did not launch: ${String((e as Error).message).split('\n')[0]}`); return; }
  setHooks({ onState: () => {} });
  setJoinPolicy({ zoom: { admissionPollMs: POLL_MS } } as any);
  try {
    const page = await browser.newPage();

    // ── the window that says "not in the call" ──
    await page.setContent(COVERED);
    check('the Leave button under the window is visible, as it was seen', await page.locator('button[aria-label="Leave"]').isVisible());
    const over = await wait(page);
    check('the window over the page: not admitted, a failed join', over.outcome === 'join_failure', JSON.stringify(over));
    check('its reason names Zoom\'s window and no person', /zoom_join_failed/.test(over.message) && !/host|reject|denied/i.test(over.message), over.message);
    check('the check after admission does not take it for the call either', (await checkForZoomAdmissionSilent(page)) === false);

    await page.setContent(LOBBY);
    const ended = await wait(page, async (n) => { if (n === 3) await page.setContent(COVERED); });
    check('the meeting ends while the bot is in the waiting room: a failed join', ended.outcome === 'join_failure', JSON.stringify(ended));

    await page.setContent(COVERED);
    const passing = await wait(page, async (n) => { if (n === 2) await page.setContent(pageWith('')); });
    check('a window that goes away again does not end the wait', passing.outcome === 'admitted', JSON.stringify(passing));

    // ── a real admission is seen at the first read, with no poll ──
    const known: Array<[string, string]> = [
      ['nothing over the page', ''],
      ['the muted microphone', modal('Your mic is muted in system or browser settings.', '<button>OK</button>')],
      ['AI Companion', modal('AI Companion is on', '<button>OK</button>')],
      ['the recording notice', modal('This meeting is being recorded', '<button>Got it</button>')],
      ['the choice of audio', '<div class="ReactModal__Content" style="width:400px;height:200px"><button>Join Audio by Computer</button></div>'],
      ['the hardware acceleration tip', '<div class="notification" role="alert">enable the option Use hardware acceleration <button aria-label="close">x</button></div>'],
      ['a feature tip', '<div class="settings-feature-tips">New here <button>OK</button></div>'],
      ['a tooltip', '<div class="relative-tooltip">You are chatting as a guest <button>Got it</button></div>'],
      ['a panel beside the call', '<div role="dialog" style="width:300px;height:300px">Participants (2)</div>'],
      ['a modal that is not shown', '<div class="zm-modal" style="display:none"><div class="zm-modal-body-title">Joining Meeting Timeout</div></div>'],
      ['the window\'s words in the chat', '<div class="chat-virtuoso-wrapper"><div class="zm-modal-body-title">Joining Meeting Timeout or Browser restriction</div></div>'],
    ];
    for (const [name, window] of known) {
      await page.setContent(pageWith(window));
      const r = await wait(page);
      check(`${name}: admitted at the first read`, r.outcome === 'admitted' && r.polls === 0, JSON.stringify(r));
    }

    // ── a window the bot does not know ──
    await page.setContent(pageWith(modal('Something new from Zoom')));
    const unknown = await wait(page, async (n) => { if (n === 6) await page.setContent(pageWith('')); });
    check('an unknown window: not in while it stands, in once it is gone', unknown.outcome === 'admitted' && unknown.polls === 6, JSON.stringify(unknown));
    await page.setContent(pageWith(modal('Something new from Zoom', '<button onclick="this.parentElement.remove()">OK</button>')));
    const swept = await wait(page);
    check('one that the popup sweep can close: admitted once it is gone, not before', swept.outcome === 'admitted' && swept.polls >= 2, JSON.stringify(swept));

    // ── after a real admission ──
    await page.setContent(pageWith(''));
    let removed = false;
    const stop = startZoomRemovalMonitor(page, () => { removed = true; });
    await page.setContent(COVERED);
    for (let t = 0; t < 20_000 && !removed; t += 250) await page.waitForTimeout(250);
    stop();
    check('the same window over a call the bot was in ends the call', removed);
  } finally { await browser.close(); }
}

main().then(() => {
  out(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
}, (e) => { out(e); process.exit(1); });
