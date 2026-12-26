/**
 * Zoom in-meeting mic control: the selectors a bot that speaks reads before and after a line.
 * Run: npx tsx src/zoom/tests/mic.test.ts
 */
import { JSDOM } from 'jsdom';
import { zoomMicButtonSelectors } from '../selectors';

let passed = 0, failed = 0;
function check(name: string, actual: unknown, expected: unknown) {
  if (actual === expected) { console.log(`  PASS  ${name}`); passed++; }
  else { console.log(`  FAIL  ${name} (expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)})`); failed++; }
}

/** The aria-label of the first element the selectors match, in selector order. */
function firstMatch(html: string): string | null {
  const doc = new JSDOM(`<!doctype html><html><body>${html}</body></html>`).window.document;
  for (const sel of zoomMicButtonSelectors) {
    const el = doc.querySelector(sel);
    if (el) return el.getAttribute('aria-label');
  }
  return null;
}

const others = '<button aria-label="Mute">Mute</button><button aria-label="Mute All"></button><button aria-label="More audio controls"></button>';

check('mic on, by the label', firstMatch(`${others}<button aria-label="mute my microphone"></button>`), 'mute my microphone');
check('mic off, by the label', firstMatch(`${others}<button aria-label="Unmute my microphone"></button>`), 'Unmute my microphone');
check('by the button itself', firstMatch(`${others}<button class="footer-button-base__button join-audio-container__btn" aria-label="Join Audio"></button>`), 'Join Audio');
check("other people's mute buttons match nothing", firstMatch(others), null);

console.log(`\n${passed} passed, ${failed} failed`);
if (failed) process.exit(1);
