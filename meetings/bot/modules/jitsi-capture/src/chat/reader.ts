/**
 * The chat reader: each new conference message, once, as `{ sender, text }`.
 *
 * The first source is the app's own state (`APP.store`, `features/chat`), which holds every
 * message whether or not the panel is open. A build without that global is read from the page,
 * and there the panel must be open.
 */
import {
  jitsiChatContainerSelectors, jitsiChatMessageSelectors, jitsiChatSenderSelectors,
  jitsiChatTextSelectors,
} from "./selectors.js";

export interface JitsiChatMessage { sender: string; text: string }

export interface JitsiChatOptions {
  log?: (m: string) => void;
  onMessage: (msg: JitsiChatMessage) => void;
  /** Poll interval for the redux source (ms). Default 1000. */
  pollMs?: number;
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
  return { sender: (m.displayName || "").trim() || "Unknown", text: m.message };
}

export function createJitsiChat(opts: JitsiChatOptions): JitsiChat {
  const log = opts.log || (() => {});
  const seenKeys = new Set<string>();
  const seenNodes = new WeakSet<Element>();
  const recent: JitsiChatMessage[] = [];
  let mode: "redux" | "dom" | null = null;
  let domContainer: Element | null = null;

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
    // First read PRIMES the cursor without emitting: history from before the bot joined
    // is not "new messages" to the embedder — but its keys are recorded, so a later store
    // replacement can never replay it.
    if (!primed) {
      for (const m of msgs) seenKeys.add(reduxKey(m));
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
    for (const sel of jitsiChatMessageSelectors) {
      const nodes = domContainer.querySelectorAll(sel);
      if (!nodes.length) continue;
      // The same sender and words on several lines are several messages: each is keyed by how many
      // such lines come before it on the page.
      const counts = new Map<string, number>();
      nodes.forEach((node) => {
        const text = firstText(node, jitsiChatTextSelectors);
        const sender = firstText(node, jitsiChatSenderSelectors) || "Unknown";
        const line = `${sender} ${text}`;
        const n = text ? (counts.get(line) ?? 0) + 1 : 0;
        if (text) counts.set(line, n);
        if (seenNodes.has(node)) return;
        seenNodes.add(node);
        if (!text || isOwnLine(node)) return;
        emit({ sender, text }, `${line} #${n}`);
      });
      return;
    }
  };

  const tick = () => { if (!pollRedux()) scanDom(); };
  const poll = setInterval(tick, opts.pollMs ?? 1000);
  tick();

  return {
    destroy() { clearInterval(poll); },
    getState() { return { mode, seen: seenKeys.size, recent: recent.slice(-10) }; },
  };
}
