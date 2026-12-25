/**
 * The chat reader: each new message in Zoom's chat panel, once, as `{ sender, text }`, and whether the chat can be
 * read at all.
 *
 * Messages are in the page only while the chat panel is open. Asked to (`openPanel`), the reader opens the panel, and
 * opens it again when it closes; what was written meanwhile is in the list then.
 *
 * A line that stood in the list at the first look is reported with `standing`: Zoom gives no time that says whether it
 * was written before the reader came. So is an old line that scrolls into view later (order.ts).
 *
 * Every line is reported, whoever's name it stands under. The one this page sent itself has `own`.
 *
 * What it logs never holds a name or a text.
 */
import { findZoomChatList, readZoomChatRows, zoomChatMessageNodes, type ZoomChatRow } from './list.js';
import type { ZoomChatMessage } from './message.js';
import { createLineOrder } from './order.js';
import { claimZoomChatSent } from './own-lines.js';
import { openZoomChatPanel, zoomChatPanelState } from './panel.js';
import { zoomChatContainerSelectors } from './selectors.js';

export type { ZoomChatMessage };

/** A line, and what is known of it beside its words. */
export interface ZoomChatLine extends ZoomChatMessage {
  /** It stood in the list before the reader's first look. */
  standing?: true;
  /** It was written from this seat. */
  own?: true;
}

/** A list shows up empty and is filled a moment later. Lines that come within this time of it count as standing. */
const FILL_MS = 500;

export interface ZoomChatOptions {
  log?: (m: string) => void;
  onMessage: (msg: ZoomChatLine) => void;
  /** The first look was taken, with that many lines in the list. */
  onFirstLook?: (lines: number) => void;
  /** Open the panel and keep it open. Left out, the reader only reads a panel that somebody opened. */
  openPanel?: boolean;
  /** `true` once the panel is open and its message list is found, after the first look. `false`
   *  once that has not been so for `patienceMs`: a line somebody writes now may go unread. */
  onReadable?: (readable: boolean) => void;
  patienceMs?: number;
  /** Interval (ms) of the panel check and rescan. New lines are read as they appear. */
  pollMs?: number;
}

export interface ZoomChat {
  destroy(): void;
  /** Structure only, to adjust the selectors on a real call: no name and no text. */
  getState(): {
    matchedContainer: string | null;
    panel: 'open' | 'closed' | null;
    readable: boolean;
    seen: number;
    candidates: Array<{ sel: string; count: number }>;
    sample: string[];
  };
}

export function createZoomChat(opts: ZoomChatOptions): ZoomChat {
  const log = opts.log || (() => {});
  const patienceMs = opts.patienceMs ?? 30_000;
  const order = createLineOrder();
  /** The text a line with an id had: one that is changed later is reported again. */
  const texts = new Map<string, string>();
  let lines = 0;
  let looked = false;
  let foundAt: number | null = null;
  let filled: ReturnType<typeof setTimeout> | undefined;
  let matchedContainer: string | null = null;
  let container: Element | null = null;
  let readable = false;
  let everReadable = false;
  let goodAt = Date.now();
  let givenUp = false;
  let strangeText = 0;

  const report = (row: ZoomChatRow, standing: boolean): void => {
    lines++;
    const own = claimZoomChatSent(row.text) || row.own;
    log(`chat: a line of ${row.text.length} characters${standing ? ', standing' : ''}${own ? ', our own' : ''}`);
    try {
      opts.onMessage({ sender: row.sender, text: row.text, ...(standing ? { standing } : {}), ...(own ? { own } : {}) });
    } catch { /* never break capture */ }
  };

  const scan = (): void => {
    if (!looked && (foundAt === null || Date.now() - foundAt < FILL_MS)) return;
    const rows = readZoomChatRows(container);
    const shown = rows.map((r) => ({ key: r.id ?? `text:${r.text}`, index: r.index }));
    const edited = (r: ZoomChatRow): boolean => r.id !== null && texts.has(r.id) && texts.get(r.id) !== r.text;
    if (!looked) {
      looked = true;
      order.firstLook(shown);
      for (const row of rows) report(row, true);
      opts.onFirstLook?.(rows.length);
    } else {
      const ages = order.look(shown);
      rows.forEach((row, i) => {
        if (ages[i] !== 'known') report(row, ages[i] === 'standing');
        else if (edited(row)) report(row, false);
      });
    }
    for (const row of rows) if (row.id) texts.set(row.id, row.text);
  };

  const observer = new MutationObserver(scan);
  const findList = (): void => {
    const found = findZoomChatList();
    if (!looked && foundAt === null && (found || zoomChatMessageNodes(null).length)) {
      foundAt = Date.now();
      filled = setTimeout(tick, FILL_MS + 20);
    }
    if ((found?.el ?? null) === container) return;
    observer.disconnect();
    container = found?.el ?? null;
    if (!found) return;
    matchedContainer = found.via;
    observer.observe(found.el, { childList: true, subtree: true, characterData: true });
    log(`chat container matched: ${found.via}`);
  };

  /** Text came into the list once it was readable, and no message was ever recognised in it: somebody writes and the
   *  reader cannot tell what. The text that is there before may be a notice of Zoom's own. */
  const hasStrangeLines = (): boolean => {
    if (lines || !container) return false;
    const length = (container.textContent || '').trim().length;
    if (!everReadable || length < strangeText) strangeText = length;
    return length > strangeText;
  };

  const judge = (good: boolean): void => {
    if (good) {
      goodAt = Date.now();
      givenUp = false;
      if (!looked || readable) return;
      readable = everReadable = true;
      log(`chat readable (${lines} line(s) seen${strangeText && !lines ? ', and text that is no message' : ''})`);
      opts.onReadable?.(true);
      return;
    }
    if (givenUp || Date.now() - goodAt < patienceMs) return;
    givenUp = true;
    readable = false;
    if (!opts.onReadable) return;
    log(`chat cannot be read (panel ${zoomChatPanelState() ?? 'unknown'}, list ${container ? 'found' : 'not found'})`);
    opts.onReadable(false);
  };

  function tick(): void {
    if (opts.openPanel && openZoomChatPanel()) log('chat panel closed — opened it');
    findList();
    let read = true;
    try { scan(); } catch { read = false; }   // a page the reader fails on is a chat it cannot read
    judge(read && zoomChatPanelState() !== 'closed' && !!(container || zoomChatMessageNodes(null).length) && !hasStrangeLines());
  }
  tick();
  const poll = window.setInterval(tick, opts.pollMs ?? 2000);

  return {
    destroy() { window.clearInterval(poll); clearTimeout(filled); observer.disconnect(); },
    getState() {
      const [node] = zoomChatMessageNodes(container);
      return {
        matchedContainer,
        panel: zoomChatPanelState(),
        readable,
        seen: lines,
        candidates: zoomChatContainerSelectors.map((sel) => ({ sel, count: document.querySelectorAll(sel).length })),
        sample: node ? Array.from(node.querySelectorAll('*')).slice(0, 25).map((e) =>
          `${e.tagName.toLowerCase()}.${(e.getAttribute('class') || '').slice(0, 50)}`
          + (e.childElementCount === 0 ? ` (${(e.textContent || '').trim().length} characters)` : '')) : [],
      };
    },
  };
}
