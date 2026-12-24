/**
 * One message of Zoom's chat, taken from its element: who wrote it and what.
 *
 * Where no selector names the sender or the text, they are told apart by their place: the name stands before the text,
 * and a time is neither.
 */
import { zoomChatSenderSelectors, zoomChatTextSelectors } from './selectors.js';

export interface ZoomChatMessage { sender: string; text: string }

const ANY_SENDER = zoomChatSenderSelectors.join(',');
const TIME = /^\d{1,2}:\d{2}(\s*(AM|PM))?$/i;

const textOf = (el: Element | null): string => el?.textContent?.trim() || '';

function senderIn(root: Element): string {
  for (const s of zoomChatSenderSelectors) {
    const t = textOf(root.querySelector(s));
    if (t) return t;
  }
  return '';
}

/** The last name in `root` that stands before `node`: the list may have the runs of several people around it. */
function senderBefore(root: Element, node: Element): string {
  for (const s of zoomChatSenderSelectors) {
    let last = '';
    for (const el of Array.from(root.querySelectorAll('*'))) {
      if (el === node) break;
      if (el.matches(s)) last = textOf(el) || last;
    }
    if (last) return last;
  }
  return '';
}

/** The first text element that neither is nor holds the sender's name. */
function textIn(node: Element): string {
  for (const s of zoomChatTextSelectors) {
    for (const el of Array.from(node.querySelectorAll(s))) {
      if (el.matches(ANY_SENDER) || el.querySelector(ANY_SENDER)) continue;
      const t = textOf(el);
      if (t) return t;
    }
  }
  return '';
}

/** Zoom labels rows like "Barbara W. said to Everyone at 10:42 AM: Hi". */
function senderFromAria(node: Element, list: Element | null): string {
  let cur: Element | null = node;
  for (let i = 0; i < 4 && cur && cur !== list; i++, cur = cur.parentElement) {
    const m = (cur.getAttribute('aria-label') || '').match(/^(.+?)\s+(?:said|to\s+Everyone|to\s+[A-Z])/i);
    if (m && m[1].trim()) return m[1].trim();
  }
  return '';
}

/** The message in `node`, or null while it holds no text. `list` bounds the search for the sender: a run of messages
 *  from one person has one header, above them, and past the list's edge every header is somebody else's. */
export function readZoomChatMessage(node: Element, list: Element | null): ZoomChatMessage | null {
  let text = textIn(node);
  let sender = senderIn(node);
  let cur: Element | null = node.parentElement;
  for (let i = 0; i < 8 && cur && cur !== list && !sender; i++, cur = cur.parentElement) sender = senderBefore(cur, node);
  if (!sender) sender = senderFromAria(node, list);

  if (!text) {
    const leaves = Array.from(node.querySelectorAll('*')).concat(node)
      .filter((e) => e.childElementCount === 0).map(textOf)
      .filter((t) => t && t !== sender && !TIME.test(t));
    if (!sender && leaves.length > 1 && leaves[0].length <= 40) sender = leaves.shift()!;
    text = leaves.reduce((a, b) => (b.length > a.length ? b : a), '');
  }
  if (!text) return null;
  // The sender's row may go on with the time ("Name  10:42 AM") or with whom it was written to.
  sender = sender.replace(/\s*\d{1,2}:\d{2}\s*(AM|PM)?\s*$/i, '').replace(/\s+to\s+(everyone|you|me)\b.*$/i, '').trim();
  return { sender: sender || 'Unknown', text };
}
