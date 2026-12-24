/**
 * The lines this page just sent, kept for a short time so the reader skips their echo.
 *
 * Meet shows the local participant's lines with no sender header, sometimes more than once. An
 * embedder that answers chat would otherwise answer itself. One set per page, shared by every
 * send path and every reader.
 */
import { normalize } from './text.js';

/** How long a sent text stays claimable as the bot's own echo (ms). */
const RECENT_SENT_TTL_MS = 120_000;

// Texts this page just sent → when, and whether the reader has already seen it rendered as the
// bot's own (unlabelled) line. Shared by every send path and every reader in the page.
const recentSent = new Map<string, { at: number; ownRendered: boolean }>();

/** Record `text` as the bot's own line so the reader skips its echo. Every send path calls it. */
export function rememberGmeetChatSent(text: string): void {
  const now = Date.now();
  for (const [t, e] of recentSent) if (now - e.at > RECENT_SENT_TTL_MS) recentSent.delete(t);
  recentSent.set(normalize(text), { at: now, ownRendered: false });
}

/** True when a rendered line reading `text` is the bot's own just-sent one.
 *  • `unlabelled` — Meet renders the local participant's lines with no sender header, and may render
 *    one line more than once (a pending node, then the confirmed one under a new id): every such
 *    render within the TTL is the bot's, and the entry stays.
 *  • labelled — a line under some sender label claims the entry once (it is consumed), unless the bot's
 *    line was already seen unlabelled: then a labelled line with the same words is a person's. */
export function claimSent(text: string, unlabelled: boolean): boolean {
  const key = normalize(text);
  const e = recentSent.get(key);
  if (!e) return false;
  if (Date.now() - e.at > RECENT_SENT_TTL_MS) { recentSent.delete(key); return false; }
  if (unlabelled) { e.ownRendered = true; return true; }
  if (e.ownRendered) return false;
  recentSent.delete(key);
  return true;
}
