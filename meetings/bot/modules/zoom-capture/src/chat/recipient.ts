/**
 * Whom a line written in Zoom's chat goes to. Zoom can send a line to one person, so nothing is sent unless the control
 * beside the field says that it goes to everyone.
 *
 * That word is the one thing here that depends on the page's language. An unknown word counts as somebody else.
 */
import {
  zoomChatPrivateSelector, zoomChatReceiverChoiceSelectors, zoomChatReceiverNameSelectors, zoomChatReceiverSelectors,
} from './selectors.js';
import { sleep, until } from './wait.js';

/** `unknown`: no control names a recipient. */
export type ZoomChatRecipient = 'everyone' | 'other' | 'unknown';

/** "Meeting group chat" is what the choice says in a meeting whose chat goes on after it: everyone in that chat. */
const EVERYONE = new Set([
  'everyone', 'everyone in meeting', 'everyone in the meeting', 'meeting group chat',
  'alle', 'jeder', 'tout le monde', 'todos', 'todo el mundo', 'tutti', 'iedereen', 'alla', 'wszyscy', 'herkes',
  'все', 'усі', '全員', '所有人', '每个人', '所有參與者', '모두', '모든 사람',
]);
const wordsOf = (el: Element): string =>
  (el.textContent || '').normalize('NFKC').toLowerCase().replace(/[()\s:]+/g, ' ').trim();
const saysEveryone = (el: Element): boolean => EVERYONE.has(wordsOf(el)) && !el.querySelector(zoomChatPrivateSelector);

const firstOf = (root: ParentNode, selectors: string[]): Element | null => {
  for (const s of selectors) {
    const el = root.querySelector(s);
    if (el) return el;
  }
  return null;
};
const control = (): HTMLElement | null => firstOf(document, zoomChatReceiverSelectors) as HTMLElement | null;

export function zoomChatRecipient(): ZoomChatRecipient {
  const at = control();
  if (!at) return 'unknown';
  // The mark of a private line may stand beside the control, not in it.
  if ((at.parentElement ?? at).querySelector(zoomChatPrivateSelector)) return 'other';
  return saysEveryone(firstOf(at, zoomChatReceiverNameSelectors) ?? at) ? 'everyone' : 'other';
}

function choices(at: Element): HTMLElement[] {
  const [own, anyMenu] = zoomChatReceiverChoiceSelectors;
  const found = Array.from(document.querySelectorAll(own));
  // Other menus of the page have the same role: only one beside the control is this one.
  return (found.length ? found : Array.from((at.parentElement ?? at).querySelectorAll(anyMenu))) as HTMLElement[];
}

/** Have the next line go to everyone: choose it when somebody else is chosen. False when it is not offered. */
export async function addressEveryone(log: (m: string) => void): Promise<boolean> {
  const now = zoomChatRecipient();
  if (now === 'everyone') return true;
  const at = control();
  if (!at) { log('chat send: no control says whom a line goes to'); return false; }
  if (!choices(at).length) at.click();
  await until(() => choices(at).length > 0, 1500);
  const everyone = choices(at).find(saysEveryone);
  if (!everyone) {
    log(`chat send: everyone is not among the ${choices(at).length} recipient(s) offered`);
    if (choices(at).length) at.click();     // close the choice again
    return false;
  }
  everyone.click();
  await sleep(0);
  const chosen = await until(() => zoomChatRecipient() === 'everyone', 1500);
  log(`chat send: the recipient was not everyone; ${chosen ? 'chose everyone' : 'and could not be changed'}`);
  return chosen;
}
