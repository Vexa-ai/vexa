/**
 * L3 boundary: Zoom's window that says "not in the call" keeps the page's Leave button from counting as the call, and no other
 * window does, in real headless Chromium.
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
import { readZoomWindow } from '../window';
import { AdmissionError } from '../../shared/admission';
import { resetEscalation } from '../../shared/escalation';
import { setJoinPolicy } from '../../_host';

const out = console.log;
let lines: string[] = [];
console.log = (...a: unknown[]) => { lines.push(a.map(String).join(' ')); };
let failed = 0, passed = 0;
const check = (name: string, ok: boolean, detail = ''): void => {
  out(`  ${ok ? '✅' : '❌'} ${name}${ok || !detail ? '' : `  — ${detail}`}`);
  if (ok) passed++; else failed++;
};

const fixture = (name: string): string => fs.readFileSync(path.join(__dirname, 'fixtures', name), 'utf8');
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

/** The shortest that the policy takes. The test sleeps a fifth of it. */
const POLL_MS = 500;
const MOST_POLLS = 60;
interface Ended { outcome: string; message: string; polls: number }
/** The real wait on `page`; `onPoll` changes the page before the n-th poll reads it. A longer wait than MOST_POLLS is given up. */
async function wait(page: Page, onPoll?: (n: number) => Promise<unknown>, timeoutMs = 20_000): Promise<Ended> {
  resetEscalation();
  let polls = 0;
  // On the page itself, not on a stand-in: the bot holds one page object for the whole call.
  const sleep = page.waitForTimeout;
  page.waitForTimeout = async (ms) => {
    if (++polls > MOST_POLLS) throw new Error('still waiting');
    await onPoll?.(polls);
    await sleep.call(page, ms / 5);
  };
  try {
    await waitForZoomMeetingAdmission(page, timeoutMs, { authenticated: true } as any);
    return { outcome: 'admitted', message: '', polls };
  } catch (e: any) {
    return { outcome: e instanceof AdmissionError ? e.outcome : 'error', message: String(e?.message), polls };
  } finally {
    page.waitForTimeout = sleep;
  }
}

async function main(): Promise<void> {
  let browser: Browser;
  try { browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] }); }
  catch (e) { out(`  ⚠️ SKIP headless Chromium did not launch: ${String((e as Error).message).split('\n')[0]}`); return; }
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

    // ── the captured pages, as they are ──
    const banner = /<div id="onetrust-banner-sdk"[\s\S]*?<\/div><\/div>/.exec(fixture('zoom-hold-host-meeting-in-progress.html'))?.[0] ?? '';
    check('the captured page has its cookie banner, an alertdialog', banner.includes('role="alertdialog"'));
    for (const name of fs.readdirSync(path.join(__dirname, 'fixtures')).filter((f) => f.endsWith('.html') && !f.includes('-made'))) {
      await page.setContent(fixture(name));
      const read = await readZoomWindow(page);
      check(`${name}: nothing on it is an unknown window`, !read.notInCall && read.unknown.length === 0, JSON.stringify(read));
    }

    // ── a real admission is seen at the first read, with no poll ──
    const known: Array<[string, string]> = [
      ['nothing over the page', ''],
      ['the muted microphone', modal('Your mic is muted in system or browser settings.', '<button>OK</button>')],
      ['AI Companion', modal('AI Companion is on', '<button>OK</button>')],
      ['the recording notice', modal('This meeting is being recorded', '<button>Got it</button>')],
      ['the choice of audio', '<div class="ReactModal__Content" style="width:400px;height:200px"><button>Join Audio by Computer</button></div>'],
      ['the hardware acceleration tip', '<div class="notification" role="alert">enable the option Use hardware acceleration <button aria-label="close">x</button></div>'],
      ['the captured cookie banner', banner],
      ['the microphone and camera dialog', '<div class="zm-modal">Use your microphone and camera <button>Allow</button><button>Continue without microphone and camera</button></div>'],
      ['the microphone dialog', '<div class="ReactModal__Content" aria-modal="true">Use your microphone <button>Allow</button></div>'],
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

    // ── a window the bot does not know changes nothing, and is named in the log once in a call ──
    const namedLines = () => lines.filter((l) => l.includes('does not know'));
    const strange = modal('Ann Example has a question', '<button>Yes</button><button>No</button>');
    {
      const call = await browser.newPage();
      await call.setContent(pageWith(strange));
      lines = [];
      const r = await wait(call);
      check('an unknown window over a call: admitted at the first read', r.outcome === 'admitted' && r.polls === 0, JSON.stringify(r));
      check('one log line says which kind it is', namedLines().length === 1 && namedLines()[0].includes('(.zm-modal, 2 button(s))'), namedLines().join(' | '));
      check('the check after admission takes it for the call too', await checkForZoomAdmissionSilent(call));
      let removed = false;
      const stop = startZoomRemovalMonitor(call, () => { removed = true; });
      await call.waitForTimeout(7_000);
      stop();
      check('the watch of the call neither ends it nor names the window again', !removed && namedLines().length === 1, `${removed} ${namedLines().length}`);
      check('with no word of the page', !namedLines().some((l) => /Ann|question|Yes/.test(l)), namedLines().join(' | '));
      await call.close();
    }
    {
      const call = await browser.newPage();
      await call.setContent(pageWith(''));
      lines = [];
      const r = await wait(call);
      check('a call with nothing over it: no such line', r.outcome === 'admitted' && namedLines().length === 0, namedLines().join(' | '));
      let removed = false;
      const stop = startZoomRemovalMonitor(call, () => { removed = true; });
      await call.setContent(pageWith(strange));
      await call.waitForTimeout(13_000);
      stop();
      check('the same window later in the call: one line, and no removal', !removed && namedLines().length === 1, `${removed} ${namedLines().join(' | ')}`);
      await call.close();
    }
    await page.setContent(LOBBY);
    const under = await wait(page, async (n) => { if (n === 3) await page.setContent(pageWith(strange)); });
    check('let in from the waiting room under such a window: admitted at the next read', under.outcome === 'admitted' && under.polls === 3, JSON.stringify(under));

    // ── the window cannot be read ──
    await page.setContent(pageWith(''));
    for (const [name, answer] of [
      ['fails', async () => { throw new Error('Execution context was destroyed'); }],
      ['never answers', () => new Promise(() => {})],
    ] as Array<[string, () => Promise<unknown>]>) {
      const evaluate = page.evaluate;
      page.evaluate = ((fn: any, arg: any) => (fn.name === 'findZoomWindow' ? answer() : evaluate.call(page, fn, arg))) as typeof page.evaluate;
      const from = Date.now();
      const r = await Promise.race([wait(page), new Promise<null>((done) => setTimeout(() => done(null), 10_000))]);
      page.evaluate = evaluate;
      check(`a read of the window that ${name}: admitted at the first read`, r?.outcome === 'admitted' && r.polls === 0 && Date.now() - from < 3_000, `${JSON.stringify(r)} ${Date.now() - from} ms`);
    }

    // ── a wait that ends under the window ──
    await page.setContent(COVERED);
    const last = await wait(page, undefined, 0);
    check('the wait ends at one read of the "not in the call" window: a failed join too', /zoom_join_failed/.test(last.message), JSON.stringify(last));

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
