/**
 * The chat reader: each new line from another participant, once, as `{ sender, text }`.
 *
 * Meet has no chat API and keeps messages in the page only while the panel is open, so the reader
 * opens the panel itself and checks again on every poll. What is on screen when the panel first
 * opens was written before the reader started: it is recorded as seen and not emitted. So is a line
 * that appears later above one of those: it is as old as they are. Meet gives no time that says more.
 */
import {
  firstMatch, findGmeetChatContainer, gmeetChatPanelState, findGmeetChatComposer,
  findGmeetChatToggle, openGmeetChatPanel,
} from './lookups.js';
import { claimSent } from './own-lines.js';
import {
  gmeetChatContainerSelectors, gmeetChatMessageSelectors, gmeetChatSenderSelectors,
  gmeetChatTextSelectors, gmeetChatSelfLabels,
} from './selectors.js';
import { normalize, fold } from './text.js';
import { isShown } from './visible.js';

export interface GmeetChatMessage { sender: string; text: string }

export interface GmeetChatOptions {
  log?: (m: string) => void;
  onMessage: (msg: GmeetChatMessage) => void;
  /** The first look was taken, with that many lines in the list. */
  onFirstLook?: (lines: number) => void;
  /** The bot's display name — a message under it is the bot's own, like "You". */
  selfName?: string;
  /** Poll interval (ms) for the panel re-check + rescan. Default 2000. */
  pollMs?: number;
  /** Minimum gap (ms) between attempts to re-open a closed panel. Default 10000. */
  reopenMs?: number;
  /** How long (ms) the list must look the same before its lines are taken as standing. Default 2000. */
  settleMs?: number;
  /** The longest (ms) the reader waits for the list to settle, counted from its first look: a chat that keeps
   *  moving is read from then on. Default three times settleMs. */
  settleCapMs?: number;
}

export interface GmeetChat {
  destroy(): void;
  getState(): {
    matchedContainer: string | null;
    matchedComposer: string | null;
    panelOpen: boolean;
    primed: boolean;
    /** Whether a line somebody writes now would be read: the panel is open, a line can be written in it, at least
     *  one line stands in it that was read, and the last look was a moment ago. */
    reading: boolean;
    seen: number;
    recent: GmeetChatMessage[];
    candidates: Array<{ sel: string; count: number }>;
  };
}

export function createGmeetChat(opts: GmeetChatOptions): GmeetChat {
  const log = opts.log || (() => {});
  const selfName = fold(opts.selfName || '');
  const reopenMs = opts.reopenMs ?? 10_000;
  const seenKeys = new Set<string>();
  /** The lines that stood there at the first look, or above one that did. */
  const standingKeys = new Set<string>();
  const recent: GmeetChatMessage[] = [];
  let matchedContainer: string | null = null;
  let matchedComposer: string | null = null;
  let container: Element | null = null;
  let panelOpen = false;
  let primed = false;
  let lastOpenAttempt = -Infinity;
  let lastLook = -Infinity;
  let linesStanding = 0;
  let lastLineKey = '';
  // What the looks before priming saw, and since when. The toggle says "open" before the list is drawn, and an empty
  // list looks the same as one not drawn yet, so the lines on screen are taken as standing only once the list has
  // looked the same for settleMs.
  let lookBefore: string | null = null;
  let lookSince = 0;
  const settleMs = opts.settleMs ?? 2000;
  const settleCapMs = opts.settleCapMs ?? 3 * settleMs;
  let firstLookAt: number | undefined;
  const pollMs = opts.pollMs ?? 2000;

  const textOf = (el: Element | null): string => normalize(el?.textContent || '');

  // The sender header is shared by a run of messages: climb from the message to the
  // nearest ancestor that names a sender (its own attribute, or a header inside it).
  const senderOf = (node: Element): string => {
    let cur: Element | null = node;
    for (let i = 0; i < 5 && cur; i++, cur = cur.parentElement) {
      const attr = normalize(cur.getAttribute('data-sender-name') || '');
      if (attr) return attr;
      if (cur === node) continue;   // a header lives beside the message, never inside it
      const t = textOf(firstMatch(cur, gmeetChatSenderSelectors));
      if (t) return t;
    }
    return '';
  };

  /** The page's own id; without one, the words and how many lines above say the same. */
  const keyOf = (node: Element, { sender, text }: GmeetChatMessage, same: Map<string, number>): string => {
    const id = node.getAttribute('data-message-id');
    if (id) return `id:${id}`;
    const words = `txt:${sender}\u0000${text}`;
    const above = same.get(words) ?? 0;
    same.set(words, above + 1);
    return `${words}\u0000${above}`;
  };

  const extract = (node: Element, same: Map<string, number>): { msg: GmeetChatMessage; key: string; unlabelled: boolean } | null => {
    const textEl = node.matches?.(gmeetChatTextSelectors.join(',')) ? node : firstMatch(node, gmeetChatTextSelectors);
    const text = textOf(textEl ?? node);
    if (!text) return null;   // not rendered yet — left unseen so a later scan reads it
    const named = senderOf(node);
    const msg = { sender: named || 'Unknown', text };
    return { msg, key: keyOf(node, msg, same), unlabelled: !named };
  };

  const isOwn = (msg: GmeetChatMessage): boolean => {
    const s = fold(msg.sender);
    return gmeetChatSelfLabels.includes(s) || (!!selfName && s === selfName);
  };

  const messageNodes = (root: ParentNode): Element[] => {
    for (const sel of gmeetChatMessageSelectors) {
      const nodes = Array.from(root.querySelectorAll(sel));
      if (nodes.length) return nodes;
    }
    return [];
  };

  const scan = () => {
    const root: ParentNode = container ?? document;
    const same = new Map<string, number>();
    const lines = messageNodes(root).flatMap((node) => extract(node, same) ?? []);
    linesStanding = lines.length;
    lastLineKey = lines.length ? lines[lines.length - 1].key : '';
    const lastStanding = lines.map((l) => standingKeys.has(l.key)).lastIndexOf(true);
    for (const [i, got] of lines.entries()) {
      if (seenKeys.has(got.key)) continue;
      seenKeys.add(got.key);
      if (!primed || i < lastStanding) { standingKeys.add(got.key); continue; }
      const justSent = claimSent(got.msg.text, got.unlabelled);
      if (isOwn(got.msg) || justSent) {
        if (justSent) log(`chat: own line skipped (${got.unlabelled ? 'unlabelled' : 'labelled'})`);
        continue;
      }
      recent.push(got.msg);
      if (recent.length > 30) recent.shift();
      log(`chat: a line of ${got.msg.text.length} characters`);   // not who wrote it, nor what
      try { opts.onMessage(got.msg); } catch { /* never break capture */ }
    }
  };

  const observer = new MutationObserver(() => { if (primed) scan(); });

  const tick = () => {
    const found = findGmeetChatContainer();
    const composer = findGmeetChatComposer();
    matchedComposer = composer?.via ?? null;
    // The toggle's own aria-pressed is the authority when it says; otherwise a visible list,
    // composer or message means the panel is open.
    const toggleSays = gmeetChatPanelState();
    panelOpen = toggleSays === 'open'
      || (toggleSays === null && !!(found || composer || messageNodes(document).some(isShown)));
    if (!panelOpen) {
      const now = Date.now();
      if (now - lastOpenAttempt >= reopenMs) {
        lastOpenAttempt = now;
        const toggle = findGmeetChatToggle();
        if (openGmeetChatPanel()) log(`chat panel closed — opened it (toggle via ${toggle?.via ?? 'none'})`);
      }
      return;
    }
    if (found && found.el !== container) {
      container = found.el;
      matchedContainer = found.via;
      observer.disconnect();
      observer.observe(container, { childList: true, subtree: true, characterData: true });
      log(`chat container matched: ${matchedContainer}`);
    }
    scan();
    lastLook = Date.now();
    const look = `${linesStanding}\u0000${lastLineKey}`;
    firstLookAt ??= Date.now();
    const waited = Date.now() - firstLookAt >= settleCapMs;
    if (!primed && !waited && look !== lookBefore) { lookBefore = look; lookSince = Date.now(); return; }
    if (!primed && !waited && Date.now() - lookSince < settleMs) return;
    if (!primed) { primed = true; log(`chat primed (${seenKeys.size} message(s) already on screen; composer via ${matchedComposer ?? 'none'})`); opts.onFirstLook?.(linesStanding); }
  };

  tick();
  const poll = setInterval(tick, pollMs);
  // Until the panel is open it is looked at often: a line written before the first look counts as an old one.
  const untilPrimed = setInterval(() => { if (primed) clearInterval(untilPrimed); else tick(); }, Math.min(pollMs, 250));

  return {
    destroy() { clearInterval(poll); clearInterval(untilPrimed); observer.disconnect(); },
    getState() {
      return {
        matchedContainer,
        matchedComposer,
        panelOpen,
        primed,
        reading: panelOpen && primed && matchedComposer !== null && linesStanding > 0
          && (container === null || container.isConnected) && Date.now() - lastLook <= 2 * pollMs,
        seen: seenKeys.size,
        recent: recent.slice(-10),
        candidates: gmeetChatContainerSelectors.map((sel) => ({ sel, count: document.querySelectorAll(sel).length })),
      };
    },
  };
}
