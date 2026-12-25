/** Whether the bot reads the chat: the page's own reader says so, and no answer is a no. */
import type { Page } from '@vexa/remote-browser';
import type { Invocation } from '../../config/index.js';
import { isChatRead } from '../chat-reading.js';

let failed = 0;
const check = (name: string, ok: boolean): void => { console.log(`  ${ok ? '✅' : '❌'} ${name}`); if (!ok) failed++; };
const inv = { platform: 'google_meet' } as Invocation;
const g = globalThis as any;
const page: any = { evaluate: async (fn: () => unknown) => fn(), frames: () => [page], mainFrame: () => page, url: () => 'https://meet.google.com/' };

check('no chat reader in the page', await isChatRead(page as Page, inv) === false);
g.__vexaGmeetChat = { getState: () => ({ reading: true }) };
check('the reader reads', await isChatRead(page as Page, inv) === true);
g.__vexaGmeetChat = { getState: () => ({ reading: false }) };
check('the reader does not read', await isChatRead(page as Page, inv) === false);
g.__vexaGmeetChat = { getState: () => ({ panelOpen: true, primed: true }) };
check('a reader that does not say', await isChatRead(page as Page, inv) === false);
page.evaluate = async () => { throw new Error('the page is gone'); };
check('the page is gone', await isChatRead(page as Page, inv) === false);
process.exit(failed ? 1 : 0);
