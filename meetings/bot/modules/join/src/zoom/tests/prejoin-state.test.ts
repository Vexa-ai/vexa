/**
 * The Zoom pre-join after the `?wpk=` redirect.
 *
 * THE BUG: 3 of 7 bot spawns on 2026-10-21 failed with a 30 s `waitForSelector(#input-for-name, …)`
 * timeout on `…/wc/<id>/join?wpk=…`; retries minutes later joined. Reproduced live: the page at the
 * `?wpk=` URL was not the pre-join but Zoom's self-refreshing hold page, "The host has another
 * meeting in progress … The page will refresh in 5 seconds", served while the host's account was
 * in a different meeting. The join knew one not-yet page (title "Error - Zoom") and read the page
 * once, 2 s after navigation; anything else went straight to the 30 s name wait, which this page
 * outlives (it opens when the host's other meeting ends, minutes later).
 *
 * The documents below are CAPTURED from app.zoom.us on 2026-10-21 (trimmed to the parts the join
 * reads; meeting ids and tokens replaced): the "Joining Meeting..." shell at the first URL, the hold
 * page, and the React pre-join. The app-only page is made from its reported wording. A fake page swaps them on a virtual clock the way Zoom does.
 *
 * No browser, no live meeting. Run: npx tsx src/zoom/tests/prejoin-state.test.ts
 */
import { JSDOM } from 'jsdom';
import * as fs from 'fs';
import * as path from 'path';
import { joinZoomMeeting, ZOOM_PREJOIN_HELD, ZOOM_NAME_INPUT_MISSING, ZOOM_APP_ONLY, ZOOM_ERROR_PAGE } from '../join';
import { AdmissionError } from '../../shared/admission';
import {
  classifyZoomPreJoin,
  snapshotZoomPreJoin,
  ZOOM_PREJOIN_SELECTORS,
  type ZoomPreJoinSnapshot,
} from '../prejoin-state';

let vnow = 1_000_000;
(Date as any).now = () => vnow;

let passed = 0, failed = 0;
const realConsoleLog = console.log;
function check(name: string, ok: boolean, detail = '') {
  if (ok) { realConsoleLog(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { realConsoleLog(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ''}`); failed++; }
}
let captured: string[] = [];
function startCapture() {
  captured = [];
  console.log = (...a: any[]) => {
    const s = a.map(String).join(' ');
    try { captured.push(JSON.parse(s).msg ?? s); } catch { captured.push(s); }
  };
}
function stopCapture(): string[] { console.log = realConsoleLog; return captured; }

const FIX = path.join(__dirname, 'fixtures');
const html = (f: string) => fs.readFileSync(path.join(FIX, f), 'utf8');
const SHELL = html('zoom-joining-shell.html');
const HOLD = html('zoom-hold-host-meeting-in-progress.html');
const PREJOIN = html('zoom-prejoin-react.html');
const APP_ONLY = html('zoom-app-only-made.html');

const FIRST_URL = 'https://app.zoom.us/wc/70000000001/join?pwd=FakeTestPass.1';
const WPK_URL = 'https://app.zoom.us/wc/70000000001/join?wpk=wcpk%7B0%7Dfake&_x_zm_rtaid=fake';

function snap(markup: string, url = WPK_URL): ZoomPreJoinSnapshot {
  const dom = new JSDOM(markup, { url });
  const g = globalThis as any;
  const saved = { document: g.document, location: g.location, getComputedStyle: g.getComputedStyle };
  g.document = dom.window.document; g.location = dom.window.location;
  g.getComputedStyle = dom.window.getComputedStyle.bind(dom.window);
  try { return snapshotZoomPreJoin(ZOOM_PREJOIN_SELECTORS); }
  finally { Object.assign(g, saved); }
}

/** `signIn`: the page Zoom sends a signed-out account to, for its first `ms` after the shell. */
interface PageOpts { redirectMs: number; holdMs: number; held?: string; signIn?: { url: string; ms: number }; prejoin?: string }

/**
 * A page that plays Zoom's sequence on the virtual clock: the shell at the first URL, the `?wpk=`
 * replacement after `redirectMs`, then the hold page until `holdMs` has passed (the page "reloads"
 * every 5 s while held), then the pre-join. `held` is the page shown while it waits.
 */
function zoomPage(opts: PageOpts) {
  let navAt = vnow;
  const current = () => {
    const t = vnow - navAt;
    if (t < opts.redirectMs) return { markup: SHELL, url: FIRST_URL };
    if (opts.signIn && t < opts.redirectMs + opts.signIn.ms) return { markup: '<title>Sign In - Zoom</title><body>Sign In</body>', url: opts.signIn.url };
    if (t < opts.redirectMs + opts.holdMs) return { markup: opts.held ?? HOLD, url: WPK_URL };
    return { markup: opts.prejoin ?? PREJOIN, url: WPK_URL };
  };
  const doc = () => { const c = current(); return new JSDOM(c.markup, { url: c.url }).window; };
  const typed: string[] = [];
  const clicked: string[] = [];
  let joinClicked = false;
  const node = (sel: string): any => ({
    first: () => node(sel),
    isVisible: async () => { try { return !!doc().document.querySelector(sel); } catch { return false; } },
    click: async () => { clicked.push(sel); },
    fill: async () => {},
    getAttribute: async () => null,
    waitFor: async () => {},
    inputValue: async () => '',
  });
  const page: any = {
    goto: async () => { navAt = vnow; },
    url: () => current().url,
    title: async () => doc().document.title,
    waitForTimeout: async (ms: number) => { vnow += ms; },
    // Playwright's waitForSelector: poll the live page until the selector matches or the time is up.
    waitForSelector: async (sel: string, o: { timeout?: number } = {}) => {
      const until = vnow + (o.timeout ?? 30_000);
      while (vnow <= until) {
        if (doc().document.querySelector(sel)) return {};
        vnow += 100;
      }
      throw new Error(`page.waitForSelector: Timeout ${o.timeout}ms exceeded waiting for ${sel}`);
    },
    waitForFunction: async () => {},
    evaluate: async (fn: any, arg?: any) => {
      if (typeof fn !== 'function') return undefined;
      const w = doc();
      const g = globalThis as any;
      const saved = { document: g.document, location: g.location, getComputedStyle: g.getComputedStyle };
      g.document = w.document; g.location = w.location; g.getComputedStyle = w.getComputedStyle.bind(w);
      try {
        const src = fn.toString();
        if (src.includes('btn.click()')) { joinClicked = true; return true; }
        return fn(arg);
      } finally { Object.assign(g, saved); }
    },
    locator: node,
    keyboard: { type: async (t: string) => { typed.push(t); }, press: async () => {} },
    isClosed: () => false,
  };
  return { page, typed, clicked, joined: () => joinClicked };
}

async function run(opts: PageOpts, meetingUrl = FIRST_URL, config: object = {}) {
  const z = zoomPage(opts);
  const t0 = vnow;
  let error: any = null;
  startCapture();
  try { await joinZoomMeeting(z.page, meetingUrl, 'Vexa', { platform: 'zoom', meetingUrl, ...config } as any); }
  catch (e) { error = e; }
  const logs = stopCapture();
  return { error, logs, typed: z.typed, joined: z.joined(), elapsedMs: vnow - t0 };
}

(async () => {
  realConsoleLog('\n=== the captured pages read as what they are ===');
  {
    const shell = classifyZoomPreJoin(snap(SHELL, FIRST_URL));
    check('the "Joining Meeting..." shell is pending (no name field yet)', shell.kind === 'pending', JSON.stringify(shell));
    const hold = classifyZoomPreJoin(snap(HOLD));
    check('the hold page is a hold', hold.kind === 'hold', JSON.stringify(hold));
    check('its headline is read', hold.kind === 'hold' && hold.headline === 'The host has another meeting in progress',
      JSON.stringify(hold));
    const loc = classifyZoomPreJoin(snap(HOLD.replace('The host has another meeting in progress', 'Der Host hat ein anderes Meeting')));
    check('a localised headline is still a hold (matched by the reload control, not the words)', loc.kind === 'hold', JSON.stringify(loc));
    check('the hold page is not read as "sign in to join" (its "sign in to start meeting" link)',
      classifyZoomPreJoin(snap(HOLD)).kind !== 'auth_required');
    const pre = classifyZoomPreJoin(snap(PREJOIN));
    check('the React pre-join has the name field', pre.kind === 'name_field', JSON.stringify(pre));
    const hidden = classifyZoomPreJoin(snap(PREJOIN.replace('id="input-for-name"', 'id="input-for-name" style="display:none"')));
    check('a hidden name input is not a name field', hidden.kind !== 'name_field', JSON.stringify(hidden));
    const err = classifyZoomPreJoin({ url: FIRST_URL, title: 'Error - Zoom', nameField: false, hold: null, text: 'This meeting link is invalid (3,001)' });
    check('"Error - Zoom" that says the link is invalid is an error page, not the host', err.kind === 'error_page', JSON.stringify(err));
    const auth = classifyZoomPreJoin({ url: FIRST_URL, title: 'Zoom', nameField: false, hold: null, text: 'Sign in to join this meeting' });
    check('a sign-in page is auth_required', auth.kind === 'auth_required');
    const wall = classifyZoomPreJoin({ url: FIRST_URL, title: 'Zoom', nameField: false, hold: null, text: 'We detected you may be a bot. Automated bots aren\u2019t allowed to join this meeting. Sign in to join' });
    check('the anti-bot wall is not a sign-in page, though it offers to sign in', wall.kind === 'bot_wall', JSON.stringify(wall));
    check('an unreadable page (navigation in flight) is pending', classifyZoomPreJoin(null).kind === 'pending');
  }

  realConsoleLog('\n=== Zoom\'s error page for the whole wait: what the page said, never the host ===');
  {
    const ERROR_PAGE = '<title>Error - Zoom</title><body><div>This meeting link is invalid (3,001)</div></body>';
    const r = await run({ redirectMs: 1500, holdMs: 24 * 3600_000, held: ERROR_PAGE });
    const msg = String(r.error?.message ?? r.error);
    check('the join fails when the wait runs out', r.error !== null, msg);
    check('the failure names the error page', msg.includes(ZOOM_ERROR_PAGE), msg);
    check('the failure does not say the host did not start', !/host did not start/i.test(msg), msg);
    check('the failure says the cause is not known',
      msg.includes('does not say whether the link is wrong or the meeting has not started'), msg);
    check('the failure carries what the page said', msg.includes('This meeting link is invalid (3,001)'), msg);
    check('the error page is not reported as a denial (the next bot may try)', !(r.error instanceof AdmissionError), msg);
  }

  realConsoleLog('\n=== the witness case: held 3 min on "another meeting in progress", then the pre-join ===');
  {
    const r = await run({ redirectMs: 1500, holdMs: 3 * 60_000 });
    check('no error (the join waits the hold out)', r.error === null, String(r.error?.message ?? r.error));
    check('the name was typed', r.typed.includes('Vexa'), JSON.stringify(r.typed));
    check('Join was clicked', r.joined);
    check('the hold was logged once, with its headline',
      r.logs.filter((l) => l.includes('self-refreshing page ("The host has another meeting in progress")')).length === 1,
      JSON.stringify(r.logs.filter((l) => /hold|self-refreshing/i.test(l))));
    check('the join finished within a few seconds of the page opening', r.elapsedMs < 3 * 60_000 + 15_000, `${r.elapsedMs}ms`);
  }

  realConsoleLog('\n=== a slow redirect (the shell lives 6 s) still finds the name field ===');
  {
    const r = await run({ redirectMs: 6000, holdMs: 0 });
    check('no error', r.error === null, String(r.error?.message ?? r.error));
    check('the name was typed', r.typed.includes('Vexa'));
  }

  realConsoleLog('\n=== a hold that never opens ends typed, host-side, after the 10-min budget ===');
  {
    const r = await run({ redirectMs: 1500, holdMs: Infinity });
    check('an AdmissionError', r.error instanceof AdmissionError, String(r.error));
    check('outcome lobby_timeout (host-side, a legitimate retry)', r.error?.outcome === 'lobby_timeout', r.error?.outcome);
    check(`the message carries ${ZOOM_PREJOIN_HELD} and the headline`,
      String(r.error?.message).includes(`${ZOOM_PREJOIN_HELD}:`) && String(r.error?.message).includes('another meeting in progress'),
      String(r.error?.message));
    check('the message says the page was the ?wpk= one, without its token',
      String(r.error?.message).includes('after the ?wpk= redirect') && !String(r.error?.message).includes('wcpk'),
      String(r.error?.message));
    check('it gave up at ~10 min, not at 30 s', r.elapsedMs >= 10 * 60_000 && r.elapsedMs < 11 * 60_000, `${r.elapsedMs}ms`);
    check('nothing was typed', r.typed.length === 0);
  }

  realConsoleLog('\n=== a page that is none of the known ones ends typed after 30 s, with what it showed ===');
  {
    const r = await run({ redirectMs: Infinity, holdMs: 0 });
    check('an AdmissionError', r.error instanceof AdmissionError, String(r.error));
    check('outcome join_failure (ours to look at)', r.error?.outcome === 'join_failure', r.error?.outcome);
    check(`the message leads with ${ZOOM_NAME_INPUT_MISSING} and quotes the page`,
      String(r.error?.message).includes(`${ZOOM_NAME_INPUT_MISSING}:`) && String(r.error?.message).includes('Joining Meeting'),
      String(r.error?.message));
    check('the message does not carry the passcode', !String(r.error?.message).includes('FakeTestPass'), String(r.error?.message));
    check('it gave up at ~30 s', r.elapsedMs >= 30_000 && r.elapsedMs < 40_000, `${r.elapsedMs}ms`);
  }

  realConsoleLog('\n=== a meeting that asks for a passcode the bot was not given ends for good ===');
  {
    const asks = PREJOIN.replace('id="input-for-name"', 'placeholder="Meeting Passcode" type="password" value=""><input id="input-for-name"');
    const r = await run({ redirectMs: 0, holdMs: 0, prejoin: asks }, 'https://app.zoom.us/wc/70000000001/join', { passcode: '' });
    check('outcome denial (permanent, never retried)', r.error instanceof AdmissionError && r.error.outcome === 'denial', String(r.error));
    check('the message leads with passcode_required', String(r.error?.message).includes('passcode_required:'), String(r.error?.message));
    check('it typed no name and did not click Join', !r.typed.includes('Vexa') && !r.joined, JSON.stringify(r.typed));
  }

  realConsoleLog('\n=== a meeting only the Zoom app may enter (end-to-end encryption) ends at once, for good ===');
  {
    const only = classifyZoomPreJoin(snap(APP_ONLY));
    check('the app-only page is app_only', only.kind === 'app_only', JSON.stringify(only));
    const browser = classifyZoomPreJoin(snap(APP_ONLY.replace('</p>', '</p><a href="#">Join from your browser</a>')));
    check('the same page with a browser link is not', browser.kind === 'pending', JSON.stringify(browser));
    const half = classifyZoomPreJoin(snap(APP_ONLY.replace('Download Now', '')));
    check('the app button alone is not', half.kind === 'pending', JSON.stringify(half));
    const form = classifyZoomPreJoin(snap(PREJOIN.replace('</body>', '<p>Join from Zoom Workplace app. Download Now</p></body>')));
    check('a name field wins over the app offer', form.kind === 'name_field', JSON.stringify(form));

    for (const config of [{}, { authenticated: true }]) {
      const who = 'authenticated' in config ? 'signed-in bot' : 'guest';
      const r = await run({ redirectMs: 1500, holdMs: Infinity, held: APP_ONLY }, FIRST_URL, config);
      check(`${who}: outcome denial (permanent, never retried)`, r.error instanceof AdmissionError && r.error.outcome === 'denial', String(r.error));
      check(`${who}: the message leads with ${ZOOM_APP_ONLY} and says what to do`,
        String(r.error?.message).includes(`${ZOOM_APP_ONLY}:`) && String(r.error?.message).includes('end-to-end encryption'), String(r.error?.message));
      check(`${who}: it does not carry the passcode`, !String(r.error?.message).includes('FakeTestPass'));
      check(`${who}: it ended within 15 s and typed nothing`, r.elapsedMs < 15_000 && r.typed.length === 0, `${r.elapsedMs}ms`);
    }

    const brief = await run({ redirectMs: 1500, holdMs: 4000, held: APP_ONLY });
    check('an app offer that gives way to the name field still joins', brief.error === null && brief.typed.includes('Vexa'), String(brief.error));

    const portal = await run({ redirectMs: 0, holdMs: 60_000, held: APP_ONLY }, 'https://zoom-portal.example.org/meeting/70000000001');
    check("on an organisation's own portal a person can still click through", portal.error === null, String(portal.error));
  }

  realConsoleLog('\n=== a saved account Zoom sends to its sign-in page is signed out ===');
  {
    const signin = 'https://zoom.us/signin?from=wc&token=fake-token';
    const r = await run({ redirectMs: 500, holdMs: 0, signIn: { url: signin, ms: Infinity } }, FIRST_URL, { authenticated: true });
    check('typed auth_session_missing (never re-spawned)', r.error instanceof AdmissionError && r.error.outcome === 'auth_session_missing', String(r.error));
    check('the reason says signed_out and carries no query', /signed_out/.test(r.error?.message) && !/fake-token/.test(r.error?.message), String(r.error?.message));
    check('it ended within seconds and typed no name', r.elapsedMs < 15_000 && r.typed.length === 0, `${r.elapsedMs}ms`);
    const passing = await run({ redirectMs: 500, holdMs: 0, signIn: { url: signin, ms: 4000 } }, FIRST_URL, { authenticated: true });
    check('a sign-in that only passes through still joins', passing.error === null && passing.joined, String(passing.error));
    const portal = await run({ redirectMs: 500, holdMs: 0, signIn: { url: 'https://meet.example.com/login/1', ms: 4000 } }, FIRST_URL, { authenticated: true });
    check("an organisation's own /login page is not Zoom's", portal.error === null, String(portal.error));
    const guest = await run({ redirectMs: 500, holdMs: 0, signIn: { url: signin, ms: 12_000 } });
    check('a guest bot has no account to be signed out of', guest.error === null, String(guest.error));
  }

  realConsoleLog(`\n${passed} passed, ${failed} failed`);
  if (failed > 0) process.exit(1);
})();
