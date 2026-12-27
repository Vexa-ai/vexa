/**
 * Google Meet removal detection against a stand-in page: no browser, no live meeting.
 * Run: npx tsx src/googlemeet/tests/removal-screens.test.ts
 */

import '../../../../../scripts/test-clock.mjs';
import { checkForGoogleRemoval, startGoogleRemovalMonitor } from '../removal';
import { googleCallControlsSelector, googleCallOverScreenTexts } from '../selectors';

const REMOVED = 'You were removed from the meeting';

/** `texts` are elements whose whole text is that string; `selectors` are visible selectors. */
function mockPage(
  texts: string[],
  opts: { selectors?: string[]; url?: string; urlThrows?: boolean; evaluateThrows?: boolean } = {},
): any {
  const state = { currentUrl: opts.url ?? 'https://meet.google.com/abc-defg-hij' };
  const selectors = opts.selectors ?? [];
  const element = (visible: boolean): any => ({
    first: () => element(visible),
    and: () => element(visible),
    isVisible: async () => visible,
    count: async () => (visible ? 1 : 0),
  });
  return {
    _state: state,
    locator: (sel: string) => element(selectors.includes(sel)),
    getByText: (text: string, o: { exact?: boolean }) =>
      element(texts.some((t) => (o?.exact ? t === text : t.toLowerCase().includes(text.toLowerCase())))),
    url: () => {
      if (opts.urlThrows) throw new Error('url unavailable');
      return state.currentUrl;
    },
    evaluate: opts.evaluateThrows
      ? async () => { throw new Error('evaluate failed'); }
      : async () => undefined,
  };
}

let passed = 0, failed = 0;
function check(name: string, actual: boolean, expected: boolean) {
  if (actual === expected) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name} (expected ${expected}, got ${actual})`); failed++; }
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

(async () => {
  console.log('\n=== Google Meet host-removal detection ===');

  // 1. Each screen is detected once the call controls are gone.
  for (const t of googleCallOverScreenTexts) {
    check(`screen detected: ${t}`, await checkForGoogleRemoval(mockPage([t])), true);
  }

  // 2. The indicators that were read before still are.
  check('"Meeting ended" still detected', await checkForGoogleRemoval(mockPage([], { selectors: ['text="Meeting ended"'] })), true);

  // 3. The same sentence in the chat of a running call is not a removal.
  check('the sentence in the chat of a running call is ignored',
    await checkForGoogleRemoval(mockPage([REMOVED], { selectors: [googleCallControlsSelector] })), false);
  check('a longer text that contains the sentence is ignored',
    await checkForGoogleRemoval(mockPage([`${REMOVED} yesterday, sorry`])), false);

  // 4. Nothing visible → not removed.
  check(
    'nothing visible → checkForGoogleRemoval = false',
    await checkForGoogleRemoval(mockPage([])),
    false,
  );

  // 5. The monitor fires onRemoval EXACTLY ONCE (interval cleared on detect).
  {
    let fired = 0;
    const stop = startGoogleRemovalMonitor(
      mockPage([REMOVED]),
      () => { fired++; },
    );
    await sleep(4900); // > 3 ticks (1500ms each): two detect and confirm, the third must not re-fire
    check('monitor fires onRemoval exactly once', fired === 1, true);
    stop();
  }

  // 6. A throwing evaluate (dismiss click) must not prevent detection.
  {
    let fired = 0;
    const stop = startGoogleRemovalMonitor(
      mockPage(['Removed from meeting'], { evaluateThrows: true }),
      () => { fired++; },
    );
    await sleep(3400);
    check('monitor fires despite evaluate failure', fired === 1, true);
    stop();
  }

  // 7. Benign page → monitor never fires.
  {
    let fired = 0;
    const stop = startGoogleRemovalMonitor(mockPage([]), () => { fired++; });
    await sleep(2000);
    check('monitor does not fire on a benign page', fired === 0, true);
    stop();
  }

  // 8. Navigation away from the meeting origin (torn-down tab / redirect) is
  //    treated as removal/end — the alive-but-navigated-away bot must not idle.
  {
    let fired = 0;
    const page = mockPage([]);
    const stop = startGoogleRemovalMonitor(page, () => { fired++; });
    page._state.currentUrl = 'about:blank'; // e.g. the tab was closed by the platform
    await sleep(2000);
    check('navigation off the meeting origin fires removal', fired === 1, true);
    stop();
  }

  // 9. Same-origin navigation (Meet moving between /xyz routes) is NOT a removal.
  {
    let fired = 0;
    const page = mockPage([]);
    const stop = startGoogleRemovalMonitor(page, () => { fired++; });
    page._state.currentUrl = 'https://meet.google.com/other-code-here'; // same origin
    await sleep(2000);
    check('same-origin navigation does not fire removal', fired === 0, true);
    stop();
  }

  // 10. A throwing url() must not break the selector lane (removal text still fires).
  {
    let fired = 0;
    const stop = startGoogleRemovalMonitor(
      mockPage([REMOVED], { urlThrows: true }),
      () => { fired++; },
    );
    await sleep(3400);
    check('throwing url() does not block selector detection', fired === 1, true);
    stop();
  }

  console.log(`\n  ${passed} passed, ${failed} failed\n`);
  if (failed > 0) process.exit(1);
})();
