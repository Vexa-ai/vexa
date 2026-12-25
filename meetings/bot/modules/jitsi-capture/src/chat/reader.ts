/**
 * The chat reader: each new conference message, once, as `{ sender, text }`.
 *
 * The first source is the app's own state (`APP.store`, `features/chat`), which holds every
 * message whether or not the panel is open. A build without that global is read from the page,
 * and there the panel must be open.
 *
 * What is there at the first look was written before the reader came. The app's state says when: such a line
 * goes out with `standing` and its time, so that the host can tell one written since the bot was let in. The
 * page says no time a program can read; its lines go out with `standing` alone.
 */
import {
  jitsiChatContainerSelectors, jitsiChatMessageSelectors, jitsiChatSenderSelectors,
  jitsiChatTextSelectors,
} from "./selectors.js";

export interface JitsiChatMessage {
  sender: string;
  text: string;
  /** When it was written, in epoch milliseconds, where the app says. */
  at?: number;
  /** It was there at the reader's first look. */
  standing?: true;
}

export interface JitsiChatOptions {
  log?: (m: string) => void;
  onMessage: (msg: JitsiChatMessage) => void;
  /** The first look was taken, with that many lines there. */
  onFirstLook?: (lines: number) => void;
  /** Poll interval for the redux source (ms). Default 1000. */
  pollMs?: number;
  /** How long (ms) the page's list must look the same before its lines are taken as standing. Default 2000. */
  settleMs?: number;
  /** The longest (ms) the reader waits for the page's list to settle, counted from its first look: a chat that keeps
   *  moving is read from then on. Default three times settleMs. */
  settleCapMs?: number;
}

export interface JitsiChat {
  destroy(): void;
  getState(): { mode: "redux" | "dom" | null; seen: number; recent: JitsiChatMessage[] };
}

/** Defensive read of the chat feature state → the RAW message list (jitsi's own array;
 *  append-only, so callers may consume it with a cursor). */
export function rawReduxMessages(): any[] | null {
  try {
    const app = (globalThis as any).APP;
    const state = app?.store?.getState?.();
    const msgs = state?.["features/chat"]?.messages;
    return Array.isArray(msgs) ? msgs : null;
  } catch {
    return null;
  }
}

/** One redux entry → an emittable message, or null for non-messages: errors, and the
 *  bot's OWN messages (messageType 'local' — echoing them back would let an embedder
 *  that auto-replies to chat converse with itself). */
function toChatMessage(m: any): JitsiChatMessage | null {
  if (!m || typeof m.message !== "string") return null;
  if (m.messageType === "error" || m.messageType === "local") return null;
  const at = Number(m.timestamp ?? NaN);
  return { sender: (m.displayName || "").trim() || "Unknown", text: m.message, ...(Number.isFinite(at) ? { at } : {}) };
}

export function createJitsiChat(opts: JitsiChatOptions): JitsiChat {
  const log = opts.log || (() => {});
  const seenKeys = new Set<string>();
  const recent: JitsiChatMessage[] = [];
  let mode: "redux" | "dom" | null = null;
  let domContainer: Element | null = null;
  let looked = false;
  // What the page showed at the looks before, and since when. The list may still be drawn at the first look, and an
  // empty list looks the same as one not drawn yet, so its lines count as standing until it has looked the same for
  // settleMs.
  let pageBefore: string | null = null;
  let pageSince = 0;
  const settleMs = opts.settleMs ?? 2000;
  const settleCapMs = opts.settleCapMs ?? 3 * settleMs;
  let pageFirstAt: number | undefined;
  const firstLook = (lines: number) => { if (!looked) { looked = true; opts.onFirstLook?.(lines); } };

  const emit = (msg: JitsiChatMessage, key: string) => {
    if (seenKeys.has(key)) return;
    seenKeys.add(key);
    recent.push(msg);
    if (recent.length > 30) recent.shift();
    log(`chat: a line of ${msg.text.length} characters`);   // not who wrote it, nor what
    try { opts.onMessage(msg); } catch { /* never break capture */ }
  };

  // ── redux source (primary) — cursor over jitsi's append-only message array, so a
  // tick costs O(new messages), not O(all messages ever). Each entry's dedup key is its
  // STABLE identity (jitsi's message id, or timestamp+sender+text), so when the store is
  // replaced (reconnect, p2p↔JVB move, history cap) the resync re-walks the array and
  // `seenKeys` suppresses everything already delivered — never a duplicate emission. ──
  const reduxKey = (m: any): string =>
    `redux:${m?.id ?? `${m?.timestamp ?? ""}:${m?.displayName ?? ""}:${m?.message ?? ""}`}`;
  let primed = false;
  let cursor = 0;
  let lastKey: string | null = null; // identity of the entry just behind the cursor
  const pollRedux = (): boolean => {
    const msgs = rawReduxMessages();
    if (msgs === null) return false;
    mode = "redux";
    // The first read is the history: a message with a time goes out marked `standing`, one without
    // says nothing about when it was written and does not. Every key is recorded, so a later store
    // replacement can never replay it.
    if (!primed) {
      for (const raw of msgs) {
        const m = toChatMessage(raw);
        if (m?.at !== undefined) emit({ ...m, standing: true }, reduxKey(raw));
        else seenKeys.add(reduxKey(raw));
      }
      firstLook(msgs.length);
      cursor = msgs.length;
      lastKey = cursor > 0 ? reduxKey(msgs[cursor - 1]) : null;
      primed = true;
      return true;
    }
    // The store was replaced when the array shrank OR the entry behind the cursor is no
    // longer the one we consumed — resync from 0 and let `seenKeys` filter.
    if (cursor > 0 && (cursor > msgs.length || reduxKey(msgs[cursor - 1]) !== lastKey)) cursor = 0;
    for (; cursor < msgs.length; cursor++) {
      const m = toChatMessage(msgs[cursor]);
      if (m) emit(m, reduxKey(msgs[cursor]));
      else seenKeys.add(reduxKey(msgs[cursor])); // non-messages count as consumed too
    }
    lastKey = cursor > 0 ? reduxKey(msgs[cursor - 1]) : lastKey;
    return true;
  };

  // ── DOM fallback ──
  const firstText = (root: Element, selectors: string[]): string => {
    for (const s of selectors) {
      const t = root.querySelector(s)?.textContent?.trim();
      if (t) return t;
    }
    return "";
  };
  // The panel marks the bot's own messages with the class `local`, on the line or its group.
  const isOwnLine = (node: Element): boolean => {
    for (let el: Element | null = node; el && el !== domContainer; el = el.parentElement) {
      if (el.classList?.contains("local")) return true;
    }
    return false;
  };
  const scanDom = () => {
    if (!domContainer) {
      for (const sel of jitsiChatContainerSelectors) {
        const el = document.querySelector(sel);
        if (el) { domContainer = el; mode = mode ?? "dom"; log(`chat container matched: ${sel}`); break; }
      }
    }
    if (!domContainer) return;
    const standing = !looked;
    let lines = 0;
    let lastKey = "";
    // The page gives a message no id: it is told by its words and how many above say the same.
    const same = new Map<string, number>();
    for (const sel of jitsiChatMessageSelectors) {
      const nodes = domContainer.querySelectorAll(sel);
      if (!nodes.length) continue;
      nodes.forEach((node) => {
        const text = firstText(node, jitsiChatTextSelectors);
        if (!text) return;
        lines++;
        const sender = firstText(node, jitsiChatSenderSelectors) || "Unknown";
        const words = `${sender}\u0000${text}`;
        const above = same.get(words) ?? 0;
        same.set(words, above + 1);
        lastKey = `dom:${words}\u0000${above}`;
        if (isOwnLine(node)) return;
        emit({ sender, text, ...(standing ? { standing } : {}) }, lastKey);
      });
      break;
    }
    const page = `${lines}\u0000${lastKey}`;
    pageFirstAt ??= Date.now();
    const waited = Date.now() - pageFirstAt >= settleCapMs;
    if (!looked && !waited && page !== pageBefore) { pageBefore = page; pageSince = Date.now(); return; }
    if (!looked && !waited && Date.now() - pageSince < settleMs) return;
    firstLook(lines);
  };

  const tick = () => { if (!pollRedux()) scanDom(); };
  const poll = setInterval(tick, opts.pollMs ?? 1000);
  tick();

  return {
    destroy() { clearInterval(poll); },
    getState() { return { mode, seen: seenKeys.size, recent: recent.slice(-10) }; },
  };
}
