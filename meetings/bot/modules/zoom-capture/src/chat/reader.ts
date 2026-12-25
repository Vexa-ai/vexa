/**
 * The chat reader: each new message in Zoom's chat panel, once, as `{ sender, text }`.
 *
 * Messages are in the page only while the chat panel is open. Where no selector names the sender
 * or the text, the short text in a message is taken as the sender and the long one as the body.
 */
import {
  zoomChatContainerSelectors, zoomChatMessageSelectors, zoomChatSenderSelectors,
  zoomChatTextSelectors,
} from './selectors.js';

export interface ZoomChatMessage { sender: string; text: string }

export interface ZoomChatOptions {
  log?: (m: string) => void;
  onMessage: (msg: ZoomChatMessage) => void;
}

export interface ZoomChat {
  destroy(): void;
  getState(): {
    matchedContainer: string | null;
    seen: number;
    recent: ZoomChatMessage[];
    candidates: Array<{ sel: string; count: number }>;
  };
}

export function createZoomChat(opts: ZoomChatOptions): ZoomChat {
  const log = opts.log || (() => {});
  const seenNodes = new WeakSet<Element>();
  const seenHashes = new Set<string>();
  const recent: ZoomChatMessage[] = [];
  let matchedContainer: string | null = null;
  let container: Element | null = null;

  const firstText = (root: Element, selectors: string[]): string => {
    for (const s of selectors) {
      const el = root.querySelector(s);
      const t = el?.textContent?.trim();
      if (t) return t;
    }
    return '';
  };

  const senderFromAria = (node: Element): string => {
    // Zoom labels rows like "Barbara W. said to Everyone at 10:42 AM: Hi".
    let cur: Element | null = node;
    for (let i = 0; i < 4 && cur; i++, cur = cur.parentElement) {
      const al = cur.getAttribute?.('aria-label') || '';
      const m = al.match(/^(.+?)\s+(?:said|to\s+Everyone|to\s+[A-Z])/i);
      if (m && m[1].trim()) return m[1].trim();
    }
    return '';
  };

  const extract = (node: Element): ZoomChatMessage | null => {
    let text = firstText(node, zoomChatTextSelectors);
    let sender = firstText(node, zoomChatSenderSelectors);

    // Sender is grouped: Zoom shows one header for a run of messages from the
    // same person. So if it isn't inside this node, climb ancestors (the group
    // wrapper carries the header), then fall back to the row's aria-label.
    if (!sender) {
      let cur: Element | null = node.parentElement;
      for (let i = 0; i < 4 && cur && !sender; i++, cur = cur.parentElement) sender = firstText(cur, zoomChatSenderSelectors);
    }
    if (!sender) sender = senderFromAria(node);

    // Body fallback: largest leaf text in the node.
    if (!text) {
      const frags = Array.from(node.querySelectorAll('*'))
        .map((e) => (e.childElementCount === 0 ? (e.textContent || '').trim() : ''))
        .filter((t) => t.length > 0);
      if (!frags.length) return null;
      const longest = frags.reduce((a, b) => (b.length > a.length ? b : a), '');
      text = longest;
      if (!sender) {
        const shortName = frags.find((f) => f !== longest && f.length <= 40 && !/^\d{1,2}:\d{2}/.test(f));
        if (shortName) sender = shortName;
      }
    }
    // Strip a trailing timestamp Zoom appends to the sender row ("Name  10:42").
    sender = sender.replace(/\s*\d{1,2}:\d{2}\s*(AM|PM)?\s*$/i, '').trim() || 'Unknown';
    if (!text) return null;
    return { sender, text };
  };

  // Structural dump of one message node — descendant tag.class[aria] + short
  // text — so selectors can be tuned against the real (changing) Zoom DOM.
  const dumpNode = (node: Element): string[] =>
    Array.from(node.querySelectorAll('*')).slice(0, 25).map((e) => {
      const cls = (e.getAttribute('class') || '').slice(0, 50);
      const aria = e.getAttribute('aria-label');
      const t = e.childElementCount === 0 ? (e.textContent || '').trim().slice(0, 30) : '';
      return `${e.tagName.toLowerCase()}${cls ? '.' + cls : ''}${aria ? '[al=' + aria.slice(0, 40) + ']' : ''}${t ? ' »' + t : ''}`;
    });

  // Zoom's own message id. With sender and text it keys a message, so the same words sent twice are
  // two messages. A row's list index is no id: it moves when earlier history loads above it.
  const messageId = (node: Element): string =>
    node.closest('[id^="chat-message-"]')?.getAttribute('id') || '';

  const emit = (node: Element) => {
    if (seenNodes.has(node)) return;
    seenNodes.add(node);
    const msg = extract(node);
    if (!msg) return;
    const hash = `${messageId(node)}\0${msg.sender}\0${msg.text}`;
    if (seenHashes.has(hash)) return; // virtuoso re-renders the same item on scroll
    seenHashes.add(hash);
    recent.push(msg);
    if (recent.length > 30) recent.shift();
    log(`chat: a line of ${msg.text.length} characters`);
    try { opts.onMessage(msg); } catch { /* never break capture */ }
  };

  const scanMessages = (root: ParentNode) => {
    for (const sel of zoomChatMessageSelectors) {
      const nodes = root.querySelectorAll(sel);
      if (nodes.length) { nodes.forEach((n) => emit(n)); return; }
    }
  };

  const findContainer = (): Element | null => {
    for (const sel of zoomChatContainerSelectors) {
      const el = document.querySelector(sel);
      if (el) { matchedContainer = sel; return el; }
    }
    return null;
  };

  // The chat panel mounts/unmounts as the user toggles it — poll for the
  // container, (re)attach the observer, and rescan existing messages.
  const observer = new MutationObserver(() => { if (container) scanMessages(container); });
  const attach = () => {
    const found = findContainer();
    if (found && found !== container) {
      container = found;
      observer.disconnect();
      observer.observe(container, { childList: true, subtree: true });
      scanMessages(container);
      log(`chat container matched: ${matchedContainer}`);
    } else if (found) {
      scanMessages(container!);
    }
  };
  attach();
  const poll = window.setInterval(attach, 2000);

  return {
    destroy() { window.clearInterval(poll); observer.disconnect(); },
    getState() {
      let sample: { sel: string; structure: string[] } | null = null;
      if (container) {
        for (const sel of zoomChatMessageSelectors) {
          const n = container.querySelector(sel);
          if (n) { sample = { sel, structure: dumpNode(n) }; break; }
        }
      }
      return {
        matchedContainer,
        seen: seenHashes.size,
        recent: recent.slice(-10),
        candidates: zoomChatContainerSelectors.map((sel) => ({ sel, count: document.querySelectorAll(sel).length })),
        sample,
      };
    },
  };
}
