/**
 * Regression guard for the Teams removal-monitor false-positive
 * (Vexa-ai/vexa#600).
 *
 * A legitimately-joined-and-admitted Teams bot was evicted ~1.5s after
 * admission because checkForTeamsRemoval() returned true on the FIRST visible
 * `teamsRemovalIndicators` selector, and that list contained generic
 * role/class patterns — `[role="alert"]`, `[role="alertdialog"]`,
 * `.error-message`, `.connection-error`, `.meeting-error`. `[role="alert"]`
 * matches ANY Teams alert region (mute toasts, captions, network blips, the
 * post-join AV-confirmation modal), none of which mean the bot was removed.
 * A benign transient alert therefore tripped a false removal → self-leave →
 * `completed(evicted)`, no transcript.
 *
 * Fix (at the point of introduction, selectors.ts): the removal indicators are
 * now the removal/"meeting ended" TEXT signals only — no generic role/class
 * catch-alls.
 *
 * Fabricated-DOM test in the same style as msteams/modals.test.ts — no
 * browser, no live meeting.
 *
 * Run: npx tsx src/msteams/tests/removal.test.ts
 */

import '../../../../../scripts/test-clock.mjs';
import { checkForTeamsRemoval, startTeamsRemovalMonitor } from '../removal';
import { teamsRemovalIndicators } from '../selectors';

/**
 * Minimal Playwright-Page stand-in. `visible` = the selectors that resolve
 * isVisible()===true. checkForTeamsRemoval iterates teamsRemovalIndicators and
 * calls page.locator(sel).and(<where a notice can stand>).first().isVisible() on each. Where a notice can
 * stand is shown on a real page in shared/tests/notice.boundary.test.ts.
 */
function mockPage(visible: string[] | (() => string[])): any {
  const shows = (sel: string) => (typeof visible === 'function' ? visible() : visible).includes(sel);
  const node = (sel: string): any => ({ first: () => node(sel), and: () => node(sel), isVisible: async () => shows(sel) });
  return { locator: node, evaluate: async () => undefined };
}

/** Whether the watch tells its caller of a removal within four reads. */
async function watchFires(page: any): Promise<boolean> {
  let fired = false;
  const stop = startTeamsRemovalMonitor(page, () => { fired = true; });
  await new Promise((r) => setTimeout(r, 6500));
  stop();
  return fired;
}

let passed = 0, failed = 0;
function check(name: string, actual: boolean, expected: boolean) {
  if (actual === expected) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name} (expected ${expected}, got ${actual})`); failed++; }
}

// Generic patterns that must NOT be treated as removal signals.
const GENERIC_ALERTS = [
  '[role="alert"]',
  '[role="alertdialog"]',
  '.error-message',
  '.connection-error',
  '.meeting-error',
];

(async () => {
  console.log('\n=== Teams removal-monitor false-positive (#600) ===');

  // 1. Benign transient alert region on screen (the reported failure: a
  //    `[role="alert"]` toast / AV-confirm modal ~1.5s after admission) must
  //    NOT be classified as a removal.
  check(
    'benign [role="alert"] visible → checkForTeamsRemoval = false',
    await checkForTeamsRemoval(mockPage(['[role="alert"]'])),
    false,
  );

  // 2. None of the generic role/class catch-alls may live in the indicator
  //    list at all — this is the point-of-introduction guard.
  for (const g of GENERIC_ALERTS) {
    check(
      `generic selector NOT in teamsRemovalIndicators: ${g}`,
      teamsRemovalIndicators.includes(g),
      false,
    );
  }

  // 3. A real removal message still trips detection (no over-correction).
  check(
    'real "removed from this meeting" text → checkForTeamsRemoval = true',
    await checkForTeamsRemoval(mockPage(['text=You\'ve been removed from this meeting'])),
    true,
  );
  check(
    'real "Meeting ended" text → checkForTeamsRemoval = true',
    await checkForTeamsRemoval(mockPage(['text=Meeting ended'])),
    true,
  );

  // 4. Nothing visible → not removed.
  check(
    'nothing visible → checkForTeamsRemoval = false',
    await checkForTeamsRemoval(mockPage([])),
    false,
  );

  // 5. The watch acts on what two reads in a row show.
  {
    const from = Date.now();
    check('a text that one read shows and the next does not is no removal',
      await watchFires(mockPage(() => (Date.now() - from < 2000 ? ['text=Meeting ended'] : []))), false);
    check('a text that stays is a removal', await watchFires(mockPage(['text=Meeting ended'])), true);
  }

  console.log(`\n  ${passed} passed, ${failed} failed\n`);
  if (failed > 0) process.exit(1);
})();
