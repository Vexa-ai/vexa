/**
 * The signed-out "Continue as guest" prejoin variant.
 *
 * THE BUG (observed 2026-12-10, self-hosted Lite, anonymous bot): Meet served a
 * prejoin with no name field at all — a single "Continue as guest" CTA. The
 * anonymous flow waits for a name input first, so it spent its whole 120s budget
 * on a field that variant never renders and exited without ever asking to join.
 * The classic lobby (name field first) was unaffected.
 *
 * WHAT THIS FILE PINS
 *   1. `probeGuestPrejoin` tells the two variants apart: a name field means the
 *      classic lane, a CTA means the guest lane, and an unsettled page says so
 *      instead of guessing.
 *   2. `googleGuestContinueSelectors` resolves the CTA and nothing else on the
 *      prejoin — not the mic/camera toggles, not the 3-dot menu.
 *
 * FIXTURE HONESTY: the DOMs below are FABRICATED from the observed screen (CTA
 * text, icon chrome), not captured. They run through jsdom's real CSS engine,
 * so they prove the location logic, not that Meet renders exactly this shape.
 */
import { JSDOM } from 'jsdom';
import { googleGuestContinueSelectors, googleNameInputSelectors } from './selectors';
import { probeGuestPrejoin } from './join';

let passed = 0;
let failed = 0;

function assert(cond: boolean, msg: string): void {
  if (cond) {
    passed++;
    console.log(`  \x1b[32mPASS\x1b[0m  ${msg}`);
  } else {
    failed++;
    console.log(`  \x1b[31mFAIL\x1b[0m  ${msg}`);
  }
}

/**
 * jsdom-backed stand-in for the two Playwright calls the probe makes:
 * `page.locator(sel).first().isVisible()` and `page.$(sel)`.
 * `:has-text("x")` is resolved the same way the sibling CTA test resolves it:
 * substring, case-insensitive, whitespace-normalized.
 */
function domPage(html: string) {
  const { window } = new JSDOM(html);
  const doc = window.document;

  /** Split a comma-separated selector list, respecting parentheses and quotes. */
  const splitSelectors = (selector: string): string[] => {
    const parts: string[] = [];
    let depth = 0;
    let quoted = false;
    let current = '';
    for (const ch of selector) {
      if (ch === '"') quoted = !quoted;
      if (!quoted && ch === '(') depth++;
      if (!quoted && ch === ')') depth--;
      if (!quoted && depth === 0 && ch === ',') {
        parts.push(current);
        current = '';
        continue;
      }
      current += ch;
    }
    parts.push(current);
    return parts.map((part) => part.trim()).filter(Boolean);
  };

  const matchOne = (selector: string): Element[] => {
    const m = /^(.*):has-text\("(.+)"\)$/.exec(selector);
    if (m) {
      const needle = m[2].toLowerCase();
      return Array.from(doc.querySelectorAll(m[1] || '*')).filter((el) =>
        (el.textContent || '').replace(/\s+/g, ' ').trim().toLowerCase().includes(needle)
      );
    }
    return Array.from(doc.querySelectorAll(selector));
  };

  const matches = (selector: string): Element[] => {
    const seen = new Set<Element>();
    for (const part of splitSelectors(selector)) {
      for (const el of matchOne(part)) seen.add(el);
    }
    return Array.from(seen);
  };
  return {
    locator: (selector: string) => ({
      first: () => ({ isVisible: async () => matches(selector).length > 0 }),
    }),
    $: async (selector: string) => matches(selector)[0] ?? null,
    matches,
  };
}

const ICON_CHROME = `
  <div class="controls">
    <button jsname="hw0c9" aria-label="Turn off microphone">
      <i class="google-material-icons">mic</i>
    </button>
    <button jsname="psRWwc" aria-label="Turn off camera">
      <i class="google-material-icons">videocam</i>
    </button>
    <button jsname="NakZHc" aria-label="More options">
      <i class="google-material-icons">more_vert</i>
    </button>
  </div>`;

/** The variant the bug is about: a CTA and no name field anywhere. */
const GUEST_CTA_ONLY = `<!doctype html><html lang="en"><body>
  ${ICON_CHROME}
  <div class="cta-row">
    <button jsname="Qx7uuf" class="UywwFc-LgbsSe"><span jsname="V67aGc">Continue as guest</span></button>
  </div>
</body></html>`;

/** The classic lane: a name field, CTA only after a name is typed. */
const CLASSIC_LOBBY = `<!doctype html><html lang="en"><body>
  <input jsname="YPqjbf" type="text" aria-label="Your name" value="">
  ${ICON_CHROME}
  <div class="cta-row">
    <button jsname="Qx7uuf" class="UywwFc-LgbsSe"><span jsname="V67aGc">Ask to join</span></button>
  </div>
</body></html>`;

/** Nothing rendered yet: neither lane can be claimed. */
const UNSETTLED = `<!doctype html><html lang="en"><body><div class="spinner"></div></body></html>`;

(async () => {
  console.log('\n=== 1. probeGuestPrejoin tells the two signed-out lanes apart ===');
  {
    const guest = await probeGuestPrejoin(domPage(GUEST_CTA_ONLY) as any, 3, 1);
    assert(guest === 'continue-as-guest', 'CTA-only prejoin resolves as "continue-as-guest"');

    const classic = await probeGuestPrejoin(domPage(CLASSIC_LOBBY) as any, 3, 1);
    assert(classic === 'name-field', 'classic prejoin resolves as "name-field"');

    const unsettled = await probeGuestPrejoin(domPage(UNSETTLED) as any, 2, 1);
    assert(unsettled === 'neither', 'a page with neither control says "neither" instead of guessing');
  }

  console.log('\n=== 2. The guest selectors hit the CTA and nothing else ===');
  {
    const page = domPage(GUEST_CTA_ONLY);
    const hit = page.matches(googleGuestContinueSelectors.join(','));
    assert(hit.length === 1, `exactly one element matches the guest CTA list (got ${hit.length})`);
    assert(
      (hit[0]?.textContent || '').includes('Continue as guest'),
      'the matched element is the "Continue as guest" button'
    );

    const toggles = page.matches(googleGuestContinueSelectors.join(',')).filter((el) =>
      /microphone|camera|More options/i.test(el.getAttribute('aria-label') || '')
    );
    assert(toggles.length === 0, 'no microphone/camera/menu control leaks into the list');

    const nameHits = page.matches(googleNameInputSelectors.join(','));
    assert(nameHits.length === 0, 'the guest variant has no name field for the classic lane to find');
  }

  console.log(`\n${failed === 0 ? '\x1b[32m' : '\x1b[31m'}${passed} passed, ${failed} failed\x1b[0m\n`);
  if (failed > 0) process.exit(1);
})();