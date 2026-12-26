/**
 * L3 boundary: a call counts as over by the meeting page's own notice only, on each browser platform, in real
 * headless Chromium. The pages are small stand-ins with the platforms' own markers for the call's controls and for
 * the chat; the checks and their selectors are the real ones.
 *
 * Where headless Chromium cannot launch the test SKIPS LOUDLY with exit 0, like the other boundary tests.
 * Run: npx tsx src/shared/tests/notice.boundary.test.ts
 */
import { chromium, type Browser, type Page } from 'playwright';
import { checkForGoogleRemoval } from '../../googlemeet/removal';
import { googleCallOverScreenTexts, googleRemovalIndicators } from '../../googlemeet/selectors';
import { checkForTeamsRemoval } from '../../msteams/removal';
import { teamsRemovalIndicators } from '../../msteams/selectors';
import { findZoomRemovalText, zoomRemovalTextQuery } from '../../zoom/removal';
import { zoomRemovalTexts } from '../../zoom/selectors';

const out = console.log;
console.log = () => {};
let failed = 0;
const check = (name: string, ok: boolean, detail = ''): void => {
  out(`  ${ok ? '✅' : '❌'} ${name}${ok || !detail ? '' : `  — ${detail}`}`);
  if (!ok) failed++;
};

interface Platform {
  name: string;
  over: (page: Page) => Promise<boolean>;
  /** What a notice of the end says. */
  phrases: string[];
  controls: string;
  /** The chat with one message in it. */
  chat: (text: string) => string;
  /** The notice of a removal over the call. */
  dialog: string;
  /** The whole page once the bot is out. */
  screen: string;
}
const phrasesOf = (selectors: string[]) => [...new Set(selectors.map((s) => s.replace(/^text="?|"$/g, '')))];

const PLATFORMS: Platform[] = [
  {
    name: 'Teams', over: checkForTeamsRemoval, phrases: phrasesOf(teamsRemovalIndicators),
    controls: '<button id="hangup-button">Leave</button>',
    chat: (text) => `<div id="chat-pane-list"><div data-tid="chat-pane-message"><span>Ann</span><div id="content-1"><p>${text}</p></div></div></div>`,
    dialog: '<div role="alertdialog"><h2>You\u2019ve been removed from this meeting</h2></div>',
    screen: '<h1>You\u2019ve been removed from this meeting</h1><button>Rejoin</button>',
  },
  {
    name: 'Google Meet', over: checkForGoogleRemoval, phrases: [...phrasesOf(googleRemovalIndicators), ...googleCallOverScreenTexts],
    controls: '<button aria-label="Leave call">x</button>',
    chat: (text) => `<div jsname="xySENc" aria-live="polite" role="list"><div data-message-id="1"><span>Ann</span><div jsname="dTKtvb"><div>${text}</div></div></div></div>`,
    dialog: '<div role="dialog"><h2>You\u2019ve been removed from the meeting</h2></div>',
    screen: '<h1>You\u2019ve been removed from the meeting</h1><button>Return to home screen</button>',
  },
  {
    name: 'Zoom', over: async (page) => (await page.evaluate(findZoomRemovalText, zoomRemovalTextQuery)) !== null, phrases: zoomRemovalTexts,
    controls: '<div style="display:none"><button aria-label="Leave">Leave</button></div>',      // Zoom hides its toolbar
    chat: (text) => `<div class="chat-container__chat-list" aria-label="Chat Message List"><div class="new-chat-message__container"><span>Ann</span><div>${text}</div></div></div>`,
    dialog: '<div class="zm-modal"><div>You have been removed from the meeting by the host</div><button>OK</button></div>',
    screen: '<div>This meeting has been ended by host</div>',
  },
];

async function main(): Promise<void> {
  let browser: Browser;
  try { browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] }); }
  catch (e) { out(`  ⚠️ SKIP headless Chromium did not launch: ${String((e as Error).message).split('\n')[0]}`); return; }
  try {
    const page = await browser.newPage();
    for (const p of PLATFORMS) {
      const over = async (...parts: string[]): Promise<boolean> => { await page.setContent(`<main>${parts.join('')}</main>`); return p.over(page); };
      const counted = async (parts: (text: string) => string[]): Promise<string[]> => {
        const wrong: string[] = [];
        for (const text of p.phrases) if (await over(...parts(text))) wrong.push(text);
        return wrong;
      };
      const inCall = await counted((t) => [p.controls, p.chat(t)]);
      check(`${p.name}: none of the ${p.phrases.length} phrases counts in the chat of a running call`, inCall.length === 0, JSON.stringify(inCall));
      const beside = await counted((t) => [p.controls, `<div role="status">${t}</div>`]);
      check(`${p.name}: nor anywhere else on the page of a running call, but in a notice over it`, beside.length === 0, JSON.stringify(beside));
      const chatOnly = await counted((t) => [p.chat(t)]);
      check(`${p.name}: nor in the chat while the call's controls are away`, chatOnly.length === 0, JSON.stringify(chatOnly));
      check(`${p.name}: a notice over the call counts`, await over(p.controls, p.chat('hello'), p.dialog));
      check(`${p.name}: the page after the call counts`, await over(p.screen));
      check(`${p.name}: a notice counts whatever the chat holds`, await over(p.chat(p.phrases[0]), p.screen));
    }
  } finally { await browser.close(); }
}

main().then(() => {
  out(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ the end of a call is read from the page\'s own notices');
  process.exit(failed ? 1 : 0);
}, (e) => { out(e); process.exit(1); });
