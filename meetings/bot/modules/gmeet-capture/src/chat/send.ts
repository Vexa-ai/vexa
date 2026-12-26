/**
 * Write a line into the meeting chat. A send counts only when it lands: the line shows in Meet's
 * message list within a bounded wait.
 *
 * Two ways in: from inside the page (`sendGmeetChatMessage`), or prepared here and typed from
 * outside by trusted input (`prepareGmeetChatSend`, then the host fills, sends and calls
 * `awaitGmeetChatLanded`).
 */
import {
  firstMatch, type GmeetChatHit, findGmeetChatContainer, findGmeetChatComposer,
  findGmeetChatSendButton, openGmeetChatPanel,
} from './lookups.js';
import { rememberGmeetChatSent } from './own-lines.js';
import { gmeetChatMessageSelectors, gmeetChatTextSelectors } from './selectors.js';
import { normalize } from './text.js';
import { isDisabled } from './visible.js';

/** Why a send did not land in the meeting chat. */
export type GmeetChatSendFailure =
  | 'empty_text'      // nothing to send
  | 'no_composer'     // no visible chat composer, even after opening the panel
  | 'not_landed'; // written and sent, but the line never showed in the message list

/** The outcome of a send: ok only once the line is in Meet's message list. */
export type GmeetChatSendResult =
  | { ok: true; composer: string; send: string }
  | { ok: false; reason: GmeetChatSendFailure; composer: string | null; send: string | null };

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** Open the panel if needed and wait (up to `waitMs`) for the composer. */
async function awaitComposer(waitMs: number): Promise<GmeetChatHit | null> {
  let composer = findGmeetChatComposer();
  if (!composer && openGmeetChatPanel()) {
    const deadline = Date.now() + waitMs;
    while (!composer && Date.now() < deadline) {
      await sleep(100);
      composer = findGmeetChatComposer();
    }
  }
  return composer;
}

/** The texts of the lines in Meet's message list (the matched list, else the whole page). */
function chatLines(): string[] {
  const root: ParentNode = findGmeetChatContainer()?.el ?? document;
  const out: string[] = [];
  for (const sel of gmeetChatMessageSelectors) {
    const nodes = Array.from(root.querySelectorAll(sel));
    if (!nodes.length) continue;
    for (const node of nodes) {
      const textEl = node.matches?.(gmeetChatTextSelectors.join(',')) ? node : firstMatch(node, gmeetChatTextSelectors);
      out.push(normalize((textEl ?? node).textContent || ''));
    }
    return out;
  }
  return out;
}

/** How many lines in the message list read exactly `text` now — the baseline a landing check
 *  compares against, so a repeat of an earlier line is told apart from it. */
export function countGmeetChatLines(text: string): number {
  const want = normalize(text);
  return chatLines().filter((t) => t === want).length;
}

/** Wait (up to `waitMs`) for one more line reading `text` than `before`. True once it shows. */
export async function awaitGmeetChatLanded(text: string, before: number, waitMs = 8000): Promise<boolean> {
  const deadline = Date.now() + waitMs;
  for (;;) {
    if (countGmeetChatLines(text) > before) return true;
    if (Date.now() >= deadline) return false;
    await sleep(Math.min(150, Math.max(1, deadline - Date.now())));
  }
}

/** Attributes the bot's trusted-input path addresses the composer and the send button by. */
export const GMEET_CHAT_COMPOSER_MARK = 'data-vexa-chat-composer';
export const GMEET_CHAT_SEND_MARK = 'data-vexa-chat-send';

/** Prepare a TRUSTED send driven from outside the page (Playwright fill + click / Enter): open the
 *  panel, find the composer and its send button, mark them with GMEET_CHAT_COMPOSER_MARK /
 *  GMEET_CHAT_SEND_MARK, and record `text` as the bot's own line. Returns the layer that found
 *  each (null when absent) and `before` — the count of list lines already reading `text`, which
 *  the caller hands to awaitGmeetChatLanded once it has sent. */
export async function prepareGmeetChatSend(
  text: string,
  opts: { log?: (m: string) => void; waitMs?: number } = {},
): Promise<{ composer: string | null; send: string | null; before: number }> {
  const log = opts.log || (() => {});
  for (const m of Array.from(document.querySelectorAll(`[${GMEET_CHAT_COMPOSER_MARK}], [${GMEET_CHAT_SEND_MARK}]`))) {
    m.removeAttribute?.(GMEET_CHAT_COMPOSER_MARK);
    m.removeAttribute?.(GMEET_CHAT_SEND_MARK);
  }
  const composer = await awaitComposer(opts.waitMs ?? 3000);
  if (!composer) { log('chat send: no visible chat composer (panel would not open)'); return { composer: null, send: null, before: 0 }; }
  composer.el.setAttribute(GMEET_CHAT_COMPOSER_MARK, '1');
  const send = findGmeetChatSendButton(composer.el);
  if (send) send.el.setAttribute(GMEET_CHAT_SEND_MARK, '1');
  rememberGmeetChatSent(text);
  const before = countGmeetChatLines(text);
  log(`chat send: composer via ${composer.via}, send button via ${send?.via ?? 'none (Enter)'}`);
  return { composer: composer.via, send: send?.via ?? null, before };
}

/** Write `text` into the meeting chat from INSIDE the page: open the panel if needed, fill the
 *  composer, click its send button, else press Enter — then wait (up to `landWaitMs`) for the line to
 *  show in the message list. ok only once it does. */
export async function sendGmeetChatMessage(
  text: string,
  opts: { log?: (m: string) => void; waitMs?: number; landWaitMs?: number } = {},
): Promise<GmeetChatSendResult> {
  const log = opts.log || (() => {});
  if (!normalize(text)) return { ok: false, reason: 'empty_text', composer: null, send: null };
  const found = await awaitComposer(opts.waitMs ?? 3000);
  if (!found) {
    log('chat send: no visible chat composer (panel would not open)');
    return { ok: false, reason: 'no_composer', composer: null, send: null };
  }
  const composer = found.el;
  const before = countGmeetChatLines(text);

  composer.focus?.();
  if (composer.getAttribute('contenteditable') === 'true') {
    composer.textContent = text;
  } else {
    // Meet's input is framework-controlled: set through the NATIVE value setter so the
    // framework's tracker sees a change, then announce it with an input event.
    const Ta = typeof HTMLTextAreaElement !== 'undefined' ? HTMLTextAreaElement : null;
    const setter = Ta ? Object.getOwnPropertyDescriptor(Ta.prototype, 'value')?.set : undefined;
    if (setter && Ta && composer instanceof Ta) setter.call(composer, text);
    else (composer as HTMLTextAreaElement).value = text;
  }
  composer.dispatchEvent(new Event('input', { bubbles: true }));
  rememberGmeetChatSent(text);

  const send = findGmeetChatSendButton(composer);
  let how: string;
  if (send && !isDisabled(send.el)) {
    send.el.click();
    how = `send:${send.via}`;
  } else {
    const init = { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true };
    const enter = typeof KeyboardEvent === 'function'
      ? new KeyboardEvent('keydown', init)
      : Object.assign(new Event('keydown', init), { key: 'Enter', code: 'Enter', keyCode: 13 });
    composer.dispatchEvent(enter);
    how = 'enter';
  }
  const landed = await awaitGmeetChatLanded(text, before, opts.landWaitMs);
  log(`chat send: composer via ${found.via}, ${how}, ${landed ? 'landed in the message list' : 'NOT in the message list'} (${text.length} characters)`);
  return landed
    ? { ok: true, composer: found.via, send: how }
    : { ok: false, reason: 'not_landed', composer: found.via, send: how };
}
