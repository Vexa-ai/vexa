/**
 * One chat send that the page never answers ends as a page error, and the line after it still goes.
 */
import type { Invocation } from '../../config/index.js';
import { createChatSender } from '../chat-send.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};
const g = globalThis as any;
g.VexaBrowserUtils = { sendZoomChatMessage: async () => ({ ok: true, send: 'button', composer: 'field' }) };
let calls = 0;
const page = {
  async evaluate(fn: (arg: never) => unknown, arg?: unknown): Promise<unknown> {
    if (++calls === 1) return new Promise(() => { /* the page never answers */ });
    return fn(arg as never);
  },
} as never;
const sender = createChatSender(page, { platform: 'zoom', botName: 'Notes' } as Invocation, { landWaitMs: 10, stepsMs: 40 });
const first = sender.send('first line');
const second = sender.send('second line');
const [one, two] = await Promise.all([first, second]);
check('a send the page never answers is a page error', !one.sent && one.reason === 'page_error', JSON.stringify(one));
check('the line after it still goes', two.sent === true, JSON.stringify(two));
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nchat send, bounded: all passed');
process.exit(0);
