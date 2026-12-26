/**
 * leaveMicrosoftTeams when the toolbar hang-up button is not on screen: the fallback must click a Teams
 * leave control in the page. The page is a jsdom document (a real CSS engine, no browser), and carries the
 * no-op window.performLeaveAction that the bot's injected browser bundle defines.
 *
 * Run: npx tsx src/msteams/tests/leave-fallback.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { JSDOM } from 'jsdom';
import type { Page } from 'playwright';
import { leaveMicrosoftTeams } from '../leave';

let passed = 0, failed = 0;
function check(name: string, actual: unknown, expected: unknown) {
  if (actual === expected) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name} (expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)})`); failed++; }
}

/** A page whose hang-up button is not found, and whose page.evaluate runs the function over `html`. */
function pageWith(html: string) {
  const dom = new JSDOM(`<!doctype html><html><body>${html}</body></html>`);
  dom.window.Element.prototype.getBoundingClientRect = function () {
    return { width: 120, height: 40, top: 0, left: 0, right: 120, bottom: 40, x: 0, y: 0, toJSON() {} } as any;
  };
  (dom.window.HTMLElement.prototype as any).scrollIntoView = function () {};
  // What the bot's browser bundle puts on every page: a leave hook that clicks nothing.
  (dom.window as any).performLeaveAction = () => undefined;
  const clicked: string[] = [];
  for (const el of Array.from(dom.window.document.querySelectorAll('button'))) {
    el.addEventListener('click', () => clicked.push(el.getAttribute('data-fixture-id') || ''));
  }
  const page = {
    isClosed: () => false,
    locator: () => ({ isVisible: async () => false, click: async () => { throw new Error('not on the page'); } }),
    async evaluate(fn: any, arg?: unknown) {
      const g = globalThis as any;
      const saved = { window: g.window, document: g.document, getComputedStyle: g.getComputedStyle };
      g.window = dom.window; g.document = dom.window.document;
      g.getComputedStyle = dom.window.getComputedStyle.bind(dom.window);
      try { return await fn(arg); } finally { Object.assign(g, saved); }
    },
  };
  return { page: page as unknown as Page, clicked };
}

(async () => {
  console.log('\n=== fallback leave: no toolbar hang-up button on screen ===');
  const { page, clicked } = pageWith(`
    <div role="dialog" aria-label="Leave the meeting?">
      <button aria-label="Close" data-fixture-id="close-x"></button>
      <button data-fixture-id="dialog-leave"><span>Leave</span></button>
    </div>`);
  const left = await leaveMicrosoftTeams(page, undefined, 'test');
  check('the fallback reports the leave as done', left, true);
  check('the leave button in the page was clicked', clicked.join(','), 'dialog-leave');

  console.log('\n=== in the call: a panel with Cancel is open beside the Leave control ===');
  {
    const { page, clicked } = pageWith(`
      <div role="complementary"><button data-fixture-id="panel-cancel">Cancel</button></div>
      <div role="toolbar"><button aria-label="Leave (Ctrl+Shift+H)" data-fixture-id="toolbar-leave"></button></div>`);
    await leaveMicrosoftTeams(page, undefined, 'test');
    check('the Leave control is clicked, not the panel\'s Cancel', clicked.join(','), 'toolbar-leave');
  }

  console.log('\n=== an organizer\'s page with no Leave control on screen ===');
  {
    const { page, clicked } = pageWith(`
      <button aria-label="End meeting" data-fixture-id="end-meeting">End meeting</button>
      <div role="complementary"><button aria-label="Close" data-fixture-id="panel-close">Close</button></div>`);
    const left = await leaveMicrosoftTeams(page, undefined, 'test');
    check('"End meeting" and a panel\'s Close are not clicked', clicked.join(','), '');
    check('and the leave is not reported as done', left, false);
  }

  console.log('\n=== the waiting room: only its Cancel is on screen ===');
  {
    const { page, clicked } = pageWith(`<div><p>Someone in the meeting should let you in soon</p><button data-fixture-id="lobby-cancel">Cancel</button></div>`);
    const left = await leaveMicrosoftTeams(page, undefined, 'test');
    check('the waiting room\'s Cancel is clicked', `${left} ${clicked.join(',')}`, 'true lobby-cancel');
  }

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})();
