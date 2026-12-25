/**
 * Write a line to everyone in Zoom's chat. A send counts only when the line shows in the message list.
 *
 * Two ways in: from inside the page (`sendZoomChatMessage`), or prepared here and typed from outside by trusted input:
 * `prepareZoomChatSend`, the host fills the marked field, `confirmZoomChatSend`, the host presses, and
 * `awaitZoomChatLanded`.
 *
 * What it logs never holds a text or a name.
 */
import { findZoomChatList, readZoomChatRows, rowsReading } from './list.js';
import { rememberZoomChatSent } from './own-lines.js';
import { openZoomChatPanel, zoomChatPanelState } from './panel.js';
import { addressEveryone, zoomChatRecipient } from './recipient.js';
import {
  zoomChatAnyFieldSelector, zoomChatComposerSelectors, zoomChatSendDisabledSelector, zoomChatSendSelectors,
  zoomFooterButtonSelector,
} from './selectors.js';
import { until } from './wait.js';
import { hasWords, sameWords } from './words.js';

export type ZoomChatSendFailure =
  | 'empty_text'
  | 'no_composer'      // no field to write in was found, and nothing says why
  | 'chat_restricted'  // the chat is off, or a line to everyone is not allowed
  | 'not_typed'        // the field did not take the whole text; nothing was sent
  | 'not_landed';      // sent, but the line never showed in the message list

export interface ZoomChatPrepared {
  /** What found the field; null when nothing can be sent, and `reason` says why. */
  composer: string | null;
  send: string | null;
  /** How many lines in the list read `text` before it is sent. */
  before: number;
  reason?: ZoomChatSendFailure;
}

export type ZoomChatSendResult =
  | { ok: true; composer: string; send: string }
  | { ok: false; reason: ZoomChatSendFailure; composer: string | null; send: string | null };

interface Options { log?: (m: string) => void; waitMs?: number }

/** What the host addresses the field and the send button by. */
export const ZOOM_CHAT_COMPOSER_MARK = 'data-vexa-chat-composer';
export const ZOOM_CHAT_SEND_MARK = 'data-vexa-chat-send';

const marked = (mark: string): HTMLElement | null => document.querySelector(`[${mark}]`) as HTMLElement | null;
const isShown = (el: Element): boolean => (el.getClientRects?.().length ?? 1) > 0;
const isDisabled = (el: Element): boolean => el.getAttribute('disabled') !== null
  || el.getAttribute('aria-disabled') === 'true' || el.matches(zoomChatSendDisabledSelector);
const usable = (el: Element): boolean => isShown(el) && !isDisabled(el);

function findComposer(): { el: HTMLElement; via: string } | null {
  for (const via of zoomChatComposerSelectors) {
    const el = Array.from(document.querySelectorAll(via)).find(usable);
    if (el) return { el: el as HTMLElement, via };
  }
  // By its place: the first field a person could write in, going outwards from the message list.
  const list = findZoomChatList()?.el;
  for (let around = list?.parentElement ?? null, i = 0; around && i < 6; around = around.parentElement, i++) {
    const el = Array.from(around.querySelectorAll(zoomChatAnyFieldSelector)).find((f) => usable(f) && !holds(list!, f));
    if (el) return { el: el as HTMLElement, via: 'beside the message list' };
  }
  return null;
}

function holds(outer: Element, inner: Element): boolean {
  for (let cur: Element | null = inner; cur; cur = cur.parentElement) if (cur === outer) return true;
  return false;
}

function findSendButton(): { el: HTMLElement; via: string } | null {
  for (const via of zoomChatSendSelectors) {
    const el = document.querySelector(via);
    if (el) return { el: el as HTMLElement, via };
  }
  return null;
}

/** With an open chat and no field in it, or a footer without a chat button, nobody here may write. */
const nobodyMayWrite = (): boolean => zoomChatPanelState() === 'open' || !!findZoomChatList()
  || (zoomChatPanelState() === null && !!document.querySelector(zoomFooterButtonSelector));

/** The lines that read `text` and may be this seat's: once the page marks any line as written from here, only those
 *  it so marks, so that somebody else writing the same words is not taken for the bot's own line. */
const readingNow = (text: string) => {
  const rows = readZoomChatRows(findZoomChatList()?.el ?? null);
  return rowsReading(text, rows.some((r) => r.own) ? rows.filter((r) => r.own) : rows);
};

/** The ids of the lines that read like the one being sent, from before it is. */
let earlier = new Set<string>();

/** Open the panel, have the line go to everyone, and mark the field and the send button for the host. */
export async function prepareZoomChatSend(text: string, opts: Options = {}): Promise<ZoomChatPrepared> {
  const log = opts.log || (() => {});
  const refuse = (reason: ZoomChatSendFailure): ZoomChatPrepared => {
    log(`chat send: not possible (${reason}, panel ${zoomChatPanelState() ?? 'unknown'})`);
    return { composer: null, send: null, before: 0, reason };
  };
  for (const mark of [ZOOM_CHAT_COMPOSER_MARK, ZOOM_CHAT_SEND_MARK]) {
    for (const el of Array.from(document.querySelectorAll(`[${mark}]`))) el.removeAttribute(mark);
  }
  if (!hasWords(text)) return refuse('empty_text');
  if (!findComposer()) openZoomChatPanel();
  await until(() => findComposer() !== null, opts.waitMs ?? 5000);
  if (!findComposer()) return refuse(nobodyMayWrite() ? 'chat_restricted' : 'no_composer');
  if (!await addressEveryone(log)) return refuse('chat_restricted');
  const composer = findComposer();          // choosing a recipient may draw the field again
  if (!composer) return refuse('no_composer');
  composer.el.setAttribute(ZOOM_CHAT_COMPOSER_MARK, '1');
  const send = findSendButton();
  send?.el.setAttribute(ZOOM_CHAT_SEND_MARK, '1');
  const same = readingNow(text);
  earlier = new Set(same.flatMap((r) => (r.id ? [r.id] : [])));
  log(`chat send: field via ${composer.via}, send button via ${send?.via ?? 'none (Enter)'}`);
  return { composer: composer.via, send: send?.via ?? null, before: same.length };
}

/** The last look before the marked field is sent: it holds the whole text, and the text goes to everyone. Resolves null
 *  when it may go. A send button that is still off loses its mark, so that the host presses Enter instead. */
export async function confirmZoomChatSend(text: string): Promise<ZoomChatSendFailure | null> {
  const composer = marked(ZOOM_CHAT_COMPOSER_MARK);
  if (!composer) return 'no_composer';
  const draft = (): string => (composer as HTMLTextAreaElement).value ?? composer.textContent ?? '';
  if (!await until(() => sameWords(draft(), text), 500)) return 'not_typed';
  const send = marked(ZOOM_CHAT_SEND_MARK);
  if (send && !await until(() => !isDisabled(send), 500)) send.removeAttribute(ZOOM_CHAT_SEND_MARK);
  if (zoomChatRecipient() !== 'everyone') return 'chat_restricted';
  rememberZoomChatSent(text);
  return null;
}

/** Wait until one more line reads `text` than before it was sent. */
export function awaitZoomChatLanded(text: string, before: number, waitMs = 8000): Promise<boolean> {
  return until(() => {
    const now = readingNow(text);
    // The list may let go of an earlier line as the new one comes in: a line with an id of its own is told by that.
    return now.length > before || now.some((r) => r.id !== null && !earlier.has(r.id));
  }, waitMs);
}

/** Replace what the field holds, as the page's own editor would see it typed. */
function typeIn(composer: HTMLElement, text: string): void {
  composer.focus?.();
  if (composer.getAttribute('contenteditable') === null) {
    const setter = typeof HTMLTextAreaElement === 'undefined' ? undefined
      : Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
    if (setter && composer instanceof HTMLTextAreaElement) setter.call(composer, text);
    else (composer as HTMLTextAreaElement).value = text;
    composer.dispatchEvent(new Event('input', { bubbles: true }));
    return;
  }
  // The editor keeps its text in a model of its own: it takes an edit of the selection, not a changed element.
  document.getSelection?.()?.selectAllChildren(composer);
  document.execCommand(text ? 'insertText' : 'delete', false, text);
}

function pressEnter(composer: HTMLElement): void {
  const key = { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true };
  composer.dispatchEvent(typeof KeyboardEvent === 'function'
    ? new KeyboardEvent('keydown', key) : Object.assign(new Event('keydown', key), { key: 'Enter' }));
}

/** The whole send from inside the page, for a host without trusted input. */
export async function sendZoomChatMessage(
  text: string, opts: Options & { landWaitMs?: number } = {},
): Promise<ZoomChatSendResult> {
  const { composer, send, before, reason } = await prepareZoomChatSend(text, opts);
  const field = marked(ZOOM_CHAT_COMPOSER_MARK);
  if (!composer || !field) return { ok: false, reason: reason ?? 'no_composer', composer, send };
  typeIn(field, text);
  const refused = await confirmZoomChatSend(text);
  if (refused) {
    typeIn(field, '');
    return { ok: false, reason: refused, composer, send };
  }
  const button = marked(ZOOM_CHAT_SEND_MARK);
  if (button) button.click();
  else pressEnter(field);
  if (!await awaitZoomChatLanded(text, before, opts.landWaitMs)) return { ok: false, reason: 'not_landed', composer, send };
  return { ok: true, composer, send: button ? `click (${send})` : 'Enter' };
}
