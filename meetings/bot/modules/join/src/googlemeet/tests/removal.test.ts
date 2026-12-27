/**
 * Regression guard for the Google Meet removal-monitor false-positive
 * (same bug class fixed for Teams in Vexa-ai/vexa#600).
 *
 * A legitimately-joined Google Meet bot was leaving live meetings mid-call
 * as `completed(evicted)` because `googleRemovalIndicators` contained generic
 * role/class catch-alls (`[role="alert"]`, `[role="alertdialog"]`,
 * `.error-message`, `.connection-error`, `.meeting-error`) and transient
 * `Reconnecting` copy. Any routine Google Meet toast or notification matched
 * `[role="alert"]` on a single poll and triggered immediate teardown.
 *
 * Fix:
 * 1. Keep `googleRemovalIndicators` strictly to explicit terminal eviction,
 *    call-ended, and permanent-disconnect text signals (no generic catch-alls
 *    or transient `Reconnecting`).
 * 2. Guard `checkForGoogleRemoval` when the in-call Leave button is still
 *    visible so only explicit eviction text can terminate an active call.
 * 3. Require 2 consecutive positive polls in `startGoogleRemovalMonitor`
 *    (with an in-flight guard so slow polls cannot overlap).
 *
 * Fabricated-DOM test in the same style as msteams/removal.test.ts — no
 * browser, no live meeting.
 *
 * Run: npx tsx src/googlemeet/tests/removal.test.ts
 */

import { checkForGoogleRemoval, startGoogleRemovalMonitor } from '../removal';
import { googleRemovalIndicators } from '../selectors';

function mockPage(visible: string[] | (() => string[])): any {
  const current = () => (typeof visible === 'function' ? visible() : visible);
  const node = (sel: string): any => ({
    first: () => node(sel),
    and: () => node(sel),               // where a notice can stand: shared/tests/notice.boundary.test.ts
    isVisible: async () => current().includes(sel),
    innerText: async () => sel,
    count: async () => (current().includes(sel) ? 1 : 0),
  });
  return {
    locator: node,
    getByText: () => node('a text no page here shows'),
    evaluate: async () => undefined,
  };
}

let passed = 0, failed = 0;
function check(name: string, actual: unknown, expected: unknown) {
  if (actual === expected) {
    console.log(`  \x1b[32mPASS\x1b[0m  ${name}`);
    passed++;
  } else {
    console.log(
      `  \x1b[31mFAIL\x1b[0m  ${name} (expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)})`,
    );
    failed++;
  }
}

const DISALLOWED_INDICATORS = [
  '[role="alert"]',
  '[role="alertdialog"]',
  '.error-message',
  '.connection-error',
  '.meeting-error',
  'text="Reconnecting"',
  'text=Reconnecting',
];

const ACTIVE_LEAVE_SELECTOR =
  'button[aria-label*="Leave call"], button[aria-label*="Leave meeting"]';

(async () => {
  console.log('\n=== Google Meet removal-monitor false-positive guard ===');

  // 1. Benign toast / alert region or transient Reconnecting banner must NOT
  //    be classified as a removal.
  check(
    'benign [role="alert"] visible → checkForGoogleRemoval = false',
    await checkForGoogleRemoval(mockPage(['[role="alert"]'])),
    false,
  );
  check(
    'transient Reconnecting banner visible → checkForGoogleRemoval = false',
    await checkForGoogleRemoval(mockPage(['text="Reconnecting"', 'text=Reconnecting'])),
    false,
  );

  // 2. Point-of-introduction guard: disallowed catch-alls / transient strings
  //    must not live in googleRemovalIndicators at all.
  for (const sel of DISALLOWED_INDICATORS) {
    check(
      `disallowed selector NOT in googleRemovalIndicators: ${sel}`,
      googleRemovalIndicators.includes(sel),
      false,
    );
  }

  // 3. Active-call guard: if the in-call Leave button is still visible,
  //    non-eviction indicators do not trigger removal, while explicit eviction
  //    text still does.
  check(
    'Connection lost while Leave call button is visible → checkForGoogleRemoval = false',
    await checkForGoogleRemoval(mockPage([ACTIVE_LEAVE_SELECTOR, 'text="Connection lost"'])),
    false,
  );
  check(
    'explicit eviction text while Leave call button is visible → checkForGoogleRemoval = true',
    await checkForGoogleRemoval(
      mockPage([ACTIVE_LEAVE_SELECTOR, 'text="You\'ve been removed from the meeting"']),
    ),
    true,
  );

  // 4. Real terminal eviction and call-ended messages still trip detection.
  check(
    'typographic apostrophe eviction text → checkForGoogleRemoval = true',
    await checkForGoogleRemoval(mockPage(['text="You’ve been removed from the meeting"'])),
    true,
  );
  check(
    'real "Meeting ended" text → checkForGoogleRemoval = true',
    await checkForGoogleRemoval(mockPage(['text="Meeting ended"'])),
    true,
  );
  check(
    'real "The call ended" text → checkForGoogleRemoval = true',
    await checkForGoogleRemoval(mockPage(['text="The call ended"'])),
    true,
  );
  check(
    'real "You returned to the home screen" text → checkForGoogleRemoval = true',
    await checkForGoogleRemoval(mockPage(['text="You returned to the home screen"'])),
    true,
  );

  // 5. Nothing visible → not removed.
  check(
    'nothing visible → checkForGoogleRemoval = false',
    await checkForGoogleRemoval(mockPage([])),
    false,
  );

  // 6. Debounce: startGoogleRemovalMonitor requires 2 consecutive hits.
  {
    const realSetInterval = globalThis.setInterval;
    const realClearInterval = globalThis.clearInterval;
    let tick: (() => Promise<void>) | null = null;
    let cleared = false;
    (globalThis as any).setInterval = (fn: () => Promise<void>) => {
      tick = fn;
      return 1;
    };
    (globalThis as any).clearInterval = () => {
      cleared = true;
    };

    try {
      let removals = 0;
      let state: string[] = [];
      const stop = startGoogleRemovalMonitor(
        mockPage(() => state),
        () => {
          removals++;
        },
      );

      // Single transient hit followed by clear poll must not fire.
      state = ['text="Meeting ended"'];
      await tick!();
      check('1st hit alone does not trigger onRemoval', removals, 0);

      state = [];
      await tick!();
      check('clear poll resets debounce counter', removals, 0);

      // Two consecutive hits fire onRemoval exactly once.
      state = ['text="Meeting ended"'];
      await tick!();
      check('1st hit after reset does not trigger onRemoval', removals, 0);

      await tick!();
      check('2nd consecutive hit triggers onRemoval once', removals, 1);
      check('monitor clears interval once removal fires', cleared, true);

      // Extra tick after removal does not double-fire.
      await tick!();
      check('extra tick does not double-fire onRemoval', removals, 1);

      stop();
    } finally {
      globalThis.setInterval = realSetInterval;
      globalThis.clearInterval = realClearInterval;
    }
  }

  console.log(`\n  ${passed} passed, ${failed} failed\n`);
  if (failed > 0) process.exit(1);
})();
