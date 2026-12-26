/**
 * Teams in-meeting mic control — the selectors a voice bot reads before it speaks (#1866).
 *
 * Live (Teams web, Oct 2026): the toolbar toggle was `<button aria-label="Mute mic">` with none of the
 * older ids, so the bot found no control and refused every line (`mic_unverified`). These fixtures run
 * teamsMicButtonSelectors through jsdom's CSS engine, as page.evaluate does.
 *
 * Run: npx tsx src/msteams/tests/mic.test.ts
 */

import { JSDOM } from 'jsdom';
import type { Page } from 'playwright';
import { muteMicrophone } from '../join-now';
import { teamsMicButtonSelectors, teamsMicOffSelector } from '../selectors';

let passed = 0, failed = 0;
function check(name: string, actual: unknown, expected: unknown) {
  if (actual === expected) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name} (expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)})`); failed++; }
}

/** The aria-label of the first element the selectors match, in selector order. */
function firstMatch(html: string): string | null {
  const doc = new JSDOM(`<!doctype html><html><body>${html}</body></html>`).window.document;
  for (const sel of teamsMicButtonSelectors) {
    const el = doc.querySelector(sel);
    if (el) return el.getAttribute('aria-label') ?? el.id;
  }
  return null;
}

const decoys = '<button aria-label="Open audio options"></button><button aria-label="Mic options"></button>';

check('current toolbar, mic on: "Mute mic" is found', firstMatch(`${decoys}<button aria-label="Mute mic"></button>`), 'Mute mic');
check('current toolbar, mic off: "Unmute mic" is found', firstMatch(`${decoys}<button aria-label="Unmute mic"></button>`), 'Unmute mic');
check('shortcut-labelled toggle is found', firstMatch(`${decoys}<button aria-label="Unmute (Ctrl+Shift+M)"></button>`), 'Unmute (Ctrl+Shift+M)');
check('legacy #microphone-button is still found', firstMatch(`<button id="microphone-button" aria-label="Mute"></button>`), 'Mute');
check('the options buttons alone match nothing', firstMatch(decoys), null);

// ── muting after "Join now": the shortcut is a toggle, so what the button shows decides ──
async function muteWith(label: string | null, others = ''): Promise<{ presses: number; label: string | null }> {
  let now = label, presses = 0;
  const shownOff = () => new JSDOM(`${others}${now === null ? '' : `<button aria-label="${now}"></button>`}`)
    .window.document.querySelector(teamsMicOffSelector) !== null;
  const page = {
    locator: () => ({ first: () => ({ isVisible: async () => shownOff() }) }),
    keyboard: { press: async () => { presses++; if (now) now = now === 'Mute mic' ? 'Unmute mic' : 'Mute mic'; } },
    waitForTimeout: async () => {},
  };
  await muteMicrophone(page as unknown as Page);
  return { presses, label: now };
}
async function muting(): Promise<void> {
  const on = await muteWith('Mute mic');
  check('mic on: pressed once, and it ends off', `${on.presses} ${on.label}`, '1 Unmute mic');
  const off = await muteWith('Unmute mic');
  check('mic already off: not pressed, and it stays off', `${off.presses} ${off.label}`, '0 Unmute mic');
  check('no button on the page: pressed once', (await muteWith(null)).presses, 1);
  const roster = '<button aria-label="Unmute Alex"></button><button aria-label="Ask to unmute"></button>';
  const beside = await muteWith('Mute mic', roster);
  check('mic on, other buttons offer to unmute someone: pressed once, and it ends off', `${beside.presses} ${beside.label}`, '1 Unmute mic');
  check('a toggle labelled just "Unmute" is read as off', (await muteWith('Unmute', roster)).presses, 0);
  check('a legacy toggle shown off is read as off', (await muteWith(null, '<button id="microphone-button" aria-label="Unmute"></button>')).presses, 0);
}

muting().then(() => {
  console.log(`\n${passed} passed, ${failed} failed`);
  if (failed) process.exit(1);
});
