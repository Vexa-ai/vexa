/**
 * A chat send given up while the page was slow types and presses nothing once the page answers, so the next line is
 * the only one in the field.
 */
import type { Invocation } from '../../config/index.js';
import { createChatSender } from '../chat-send.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const done: string[] = [];
let field = '';
let prepares = 0;
const page = {
  async evaluate(_fn: unknown, arg?: { name?: string }): Promise<unknown> {
    if (arg?.name === 'prepareZoomChatSend') {
      if (++prepares === 1) await sleep(80);   // the page is slow, not dead
      return { composer: 'field', send: 'button', before: 0 };
    }
    if (arg?.name === 'confirmZoomChatSend') return null;
    if (arg?.name === 'awaitZoomChatLanded') return true;
    return null;
  },
  locator() {
    const one = {
      async fill(text: string) { field = text; done.push(`fill:${text}`); },
      async isEnabled() { return true; },
      async click() { done.push(`send:${field}`); },
      async press() { done.push(`enter:${field}`); },
    };
    return { first: () => one };
  },
} as never;
const sender = createChatSender(page, { platform: 'zoom', botName: 'Notes' } as Invocation, { landWaitMs: 10, stepsMs: 30 });
const [one, two] = await Promise.all([sender.send('first line'), sender.send('second line')]);
await sleep(150);
check('the slow send is a page error', !one.sent && one.reason === 'page_error', JSON.stringify(one));
check('the next line goes', two.sent === true, JSON.stringify(two));
check('the given-up send typed and pressed nothing', !done.some((d) => d.includes('first line')), JSON.stringify(done));
check('only the next line was sent', done.filter((d) => d.startsWith('send:')).join() === 'send:second line', JSON.stringify(done));
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nchat send, given up: all passed');
process.exit(0);
