/**
 * A Join button that stays disabled. The form is the captured React pre-join; the page around it is made: it enables
 * Join as Zoom does, and can empty the form once after the bot typed, or show a passcode field or the captcha late.
 *
 * No browser, no live meeting. Run: npx tsx src/zoom/tests/join-button.test.ts
 */
import { JSDOM } from 'jsdom';
import * as fs from 'fs';
import * as path from 'path';
import { joinZoomMeeting, ZOOM_JOIN_DISABLED } from '../join';
import { AdmissionError } from '../../shared/admission';
import { zoomNameInputSelector, zoomJoinButtonSelector, zoomPasscodeInputSelector } from '../selectors';

let vnow = 1_000_000;
(Date as any).now = () => vnow;

const out = console.log;
let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail = '') {
  out(`  ${ok ? '\x1b[32mPASS' : '\x1b[31mFAIL'}\x1b[0m  ${name}${ok || !detail ? '' : ` — ${detail}`}`);
  if (ok) passed++; else failed++;
}

const FORM = fs.readFileSync(path.join(__dirname, 'fixtures', 'zoom-prejoin-react.html'), 'utf8');
const NAME = 'Vexa Listener';

interface Late {
  /** Draws the form again, empty, this long after the bot typed. */
  emptiedAfterMs?: number;
  /** Shows a passcode field this long after the bot typed; -1 shows it from the start. */
  passcodeAfterMs?: number;
  /** The meeting's passcode: any other brings the form back 3.5 s after Join, with the field marked invalid. */
  rightPasscode?: string;
  /** Shows the permission dialog this long after the bot typed; Join is enabled only once it is allowed. */
  dialogAfterMs?: number;
  /** A dialog lies over the name field from the start and takes the keys. It goes by its close button, by Escape, or not at all. */
  over?: 'button' | 'escape' | 'stays';
  /** What that dialog says. */
  overSays?: string;
  /** Zoom shows its captcha and never enables Join. */
  captcha?: boolean;
  /** Words on the page beside the form, with Join disabled for good. */
  says?: string;
}

function formPage(late: Late) {
  const w = new JSDOM(FORM, { url: 'https://app.zoom.us/wc/70000000001/join?wpk=fake' }).window;
  const d = w.document;
  const one = (sel: string) => d.querySelector(sel) as HTMLInputElement | null;
  if (late.captcha) (d.querySelector('.CaptchaContainer')!.parentElement as HTMLElement).style.display = 'block';
  if (late.says) d.body.append(late.says);
  let typedAt: number | null = null, emptied = false, joined = false, allowed = false;
  let typedTimes = 0, refusedAt = Infinity, leaves = Infinity;
  let focused: HTMLInputElement | null = null;
  if (late.over) {
    d.body.insertAdjacentHTML('beforeend', `<div id="over"><div class="zm-modal" role="dialog"><p>${late.overSays ?? 'Words of the dialog'}</p><button>Learn more</button>${late.over === 'button' ? '<button aria-label="close"></button>' : ''}</div></div>`);
    d.querySelector('#over [aria-label="close"]')?.addEventListener('click', () => d.getElementById('over')!.remove());
  }
  // jsdom lays nothing out: the field has a place here, and what lies on it is the dialog while there is one.
  one(zoomNameInputSelector)!.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 40 }) as DOMRect;
  d.elementFromPoint = () => d.querySelector('#over .zm-modal') ?? one(zoomNameInputSelector);
  const settle = () => {
    if (vnow >= leaves) { d.body.innerHTML = 'in the meeting'; return; }
    if (vnow >= refusedAt) one(zoomPasscodeInputSelector)?.setAttribute('aria-invalid', 'true');
    if (typedAt !== null && !emptied && late.emptiedAfterMs !== undefined && vnow - typedAt >= late.emptiedAfterMs) {
      one(zoomNameInputSelector)!.value = ''; emptied = true;
    }
    if (late.passcodeAfterMs !== undefined && (late.passcodeAfterMs < 0 || typedAt !== null && vnow - typedAt >= late.passcodeAfterMs) && !one(zoomPasscodeInputSelector)) {
      const field = d.createElement('input'); field.id = 'input-for-pwd'; one(zoomNameInputSelector)!.after(field);
    }
    const passcode = one(zoomPasscodeInputSelector);
    const ready = !!one(zoomNameInputSelector)!.value && (!passcode || !!passcode.value) && !late.captcha && !late.says
      && (late.dialogAfterMs === undefined || allowed);
    one(zoomJoinButtonSelector)!.classList.toggle('disabled', !ready);
  };
  const inPage = (fn: any, arg: any) => {
    settle();
    const g = globalThis as any, saved = { document: g.document, location: g.location, getComputedStyle: g.getComputedStyle };
    g.document = d; g.location = w.location; g.getComputedStyle = w.getComputedStyle.bind(w);
    // From its source, as a browser runs it: a name from this process does not exist there.
    try { return new Function(`return (${fn.toString()})`)()(arg); } finally { Object.assign(g, saved); }
  };
  one(zoomJoinButtonSelector)!.addEventListener('click', () => {
    if (late.rightPasscode === undefined || one(zoomPasscodeInputSelector)?.value === late.rightPasscode) { joined = true; if (late.rightPasscode) leaves = vnow + 3_500; }
    else refusedAt = vnow + 3_500;
  });
  const dialogUp = () => !allowed && typedAt !== null && late.dialogAfterMs !== undefined && vnow - typedAt >= late.dialogAfterMs;
  const node = (sel: string): any => ({
    first: () => node(sel),
    isVisible: async () => { settle(); if (sel.includes('"Allow"')) return dialogUp(); try { return !!d.querySelector(sel); } catch { return false; } },
    click: async (o: { force?: boolean } = {}) => { if (sel.includes('"Allow"')) allowed = true; else if (d.getElementById('over') && !o.force) { vnow += 5_000; throw new Error('the dialog intercepts the click'); } else focused = one(sel); },
    fill: async (v: string) => { focused = d.getElementById('over') ? null : one(sel); const field = one(sel); if (field) field.value = v; },
    getAttribute: async () => null, waitFor: async () => {}, inputValue: async () => one(sel)?.value ?? '',
  });
  const page: any = {
    goto: async () => {}, url: () => w.location.href, title: async () => d.title, isClosed: () => false, locator: node,
    waitForTimeout: async (ms: number) => { vnow += ms; },
    waitForFunction: async (fn: any, arg: any, o: { timeout: number }) => {
      for (const until = vnow + o.timeout; vnow <= until; vnow += 100) { const got = inPage(fn, arg); if (got) return { jsonValue: async () => got }; }
      throw new Error('the time is up');
    },
    evaluate: async (fn: any, arg: any) => inPage(fn, arg),
    keyboard: { press: async (key: string) => { if (key === 'Escape' && late.over === 'escape') d.getElementById('over')?.remove(); }, type: async (t: string) => { typedTimes++; vnow += 500; if (focused) focused.value += t; typedAt ??= vnow; } },
  };
  return { page, joined: () => joined, name: () => one(zoomNameInputSelector)?.value, passcode: () => one(zoomPasscodeInputSelector)?.value, over: () => !!d.getElementById('over'), typed: () => typedTimes };
}

async function run(late: Late, config: object = {}) {
  const z = formPage(late), t0 = vnow;
  let error: any = null;
  const logs: string[] = [];
  console.log = (...a: unknown[]) => { logs.push(a.map(String).join(' ')); };
  try { await joinZoomMeeting(z.page, 'https://zoom.us/j/70000000001', NAME, { platform: 'zoom', ...config } as any); }
  catch (e) { error = e; } finally { console.log = out; }
  return { error, message: String(error?.message ?? ''), logs: logs.join('\n'), joined: z.joined(), name: z.name(), passcode: z.passcode(), over: z.over(), typed: z.typed(), ms: vnow - t0 };
}

(async () => {
  out('\n=== the form as usual ===');
  const usual = await run({});
  check('joins, with one look at the form', usual.joined && !usual.error && !usual.logs.includes('Join disabled'), usual.message);

  out('\n=== the form is drawn again after the bot typed ===');
  const again = await run({ emptiedAfterMs: 0 });
  check('the name is typed again and the bot joins', again.joined && !again.error && again.name === NAME, `${again.name} ${again.message}`);
  check('the log says what the form lacked', again.logs.includes('join=disabled name=0 characters passcode=absent captcha=not shown covered by nothing'), again.logs);

  out('\n=== a dialog lies over the name field ===');
  for (const [over, how] of [['button', 'pressed its close button'], ['escape', 'pressed Escape']] as const) {
    const r = await run({ over });
    check(`${how}: the name is typed again and the bot joins`, r.joined && !r.error && r.name === NAME && r.logs.includes(`${how}; now covered by nothing`), `${r.name} ${r.message}`);
  }
  const stays = await run({ over: 'stays' });
  check('one that stays: ends as join_disabled and names it', stays.error?.outcome === 'join_failure' && stays.message.includes('name=0 characters') && stays.message.includes('covered by div[dialog].zm-modal'), stays.message);
  check('its words are in no line', !(stays.message + stays.logs).includes('Words of the dialog'));
  check('the first log line about the name says that it did not arrive', stays.logs.includes(`holds 0 of ${NAME.length} characters`), stays.logs);

  out('\n=== a page that refuses the bot lies over the name field: nothing is closed, nothing is typed again ===');
  const filler = 'Text before it. '.repeat(200);   // longer than what the page snapshot keeps
  for (const [what, overSays] of [
    ['the wall for bots', 'We detected you may be a bot. Automated bots aren\u2019t allowed to join this meeting.'],
    ['a sign-in request', 'Sign in to join this meeting'],
  ]) for (const over of ['button', 'escape'] as const) {
    const r = await run({ over, overSays: filler + overSays });
    check(`${what}, closable by ${over}: still there, typed once, left to the admission check`, r.over && r.typed === 1 && !r.error, `${r.over} ${r.typed} ${r.message}`);
  }
  const behind = await run({ over: 'button', captcha: true });
  check('a captcha: still there, typed once, named', behind.over && behind.typed === 1 && behind.message.includes('captcha=shown'), `${behind.over} ${behind.typed} ${behind.message}`);

  out('\n=== a permission dialog comes late ===');
  const dialog = await run({ dialogAfterMs: 0 });
  check('it is allowed, and the bot joins', dialog.joined && !dialog.error && dialog.logs.includes('Granted audio permission'), dialog.message);

  out('\n=== the link carries no passcode and Zoom asks for it at once ===');
  const asked = await run({ passcodeAfterMs: -1 });
  check('ends at once as passcode_required', asked.error instanceof AdmissionError && asked.message.includes('passcode_required:') && asked.ms < 10_000, `${asked.ms} ${asked.message}`);
  const given = await run({ passcodeAfterMs: -1 }, { passcode: 'FakePass1' });
  check('a passcode the bot has is filled, and it joins', given.joined && given.passcode === 'FakePass1', given.message);

  out('\n=== Zoom answers the passcode after Join ===');
  const wrong = await run({ passcodeAfterMs: -1, rightPasscode: 'FakePass2' }, { passcode: 'FakePass1' });
  check('a wrong one ends for good as password_wrong, soon, and is in no line', wrong.error?.outcome === 'denial' && wrong.message.includes('password_wrong:') && wrong.ms < 15_000 && !(wrong.message + wrong.logs).includes('FakePass1'), `${wrong.ms} ${wrong.message}`);
  const right = await run({ passcodeAfterMs: -1, rightPasscode: 'FakePass1' }, { passcode: 'FakePass1' });
  check('a right one joins', right.joined && !right.error, right.message);
  check('a form without a passcode field is not waited on', usual.ms < 5_000, `${usual.ms}`);

  out('\n=== the passcode field comes late ===');
  const late = await run({ passcodeAfterMs: 0 }, { passcode: 'FakePass1' });
  check('a passcode the bot has is filled, and it joins', late.joined && !late.error && late.passcode === 'FakePass1', late.message);
  check('the passcode is in no log line', !late.logs.includes('FakePass1'));
  const none = await run({ passcodeAfterMs: 0 });
  check('without one the join ends for good as passcode_required', none.error instanceof AdmissionError && none.error.outcome === 'denial' && none.message.includes('passcode_required:'), none.message);

  out('\n=== Zoom keeps Join disabled ===');
  const kept = await run({ captcha: true });
  check(`ends as ${ZOOM_JOIN_DISABLED}, a failed join and not a refusal`, kept.error instanceof AdmissionError && kept.error.outcome === 'join_failure' && kept.message.includes(`${ZOOM_JOIN_DISABLED}:`), String(kept.error));
  check('says what stood in the way, and not the name', kept.message.includes('captcha=shown') && !kept.message.includes(NAME), kept.message);
  check('within half a minute', kept.ms < 30_000, `${kept.ms}`);
  const wall = await run({ says: 'We detected you may be a bot. Sign in to join' });
  check('a wall on the page is left to the admission check, which names it', !wall.error, wall.message);

  out(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})();
