/**
 * Write a message into the conference chat through the conference's own `sendTextMessage`, and see whether it came back:
 * the conference shows a line, the sender's own too, only once its server sent it round. A refused line comes back as an
 * error with its text instead; an error about anything else says nothing of this line.
 */
import { rawReduxMessages } from './reader.js';

/** Send a text message into the conference chat via the app's own API.
 *  Returns false when the API is unavailable (custom build / not joined). */
export function sendJitsiChatMessage(text: string): boolean {
  try {
    const room = (globalThis as any).APP?.conference?._room;
    if (room?.sendTextMessage) { room.sendTextMessage(text); return true; }
    return false;
  } catch {
    return false;
  }
}

/** `shown`: the line is in the conference's chat. `unseen`: it was sent, and this app has no chat list to look in.
 *  `not_landed`: refused, or not shown in time. `no_chat_api`: nothing was sent. */
export type JitsiChatPost = 'shown' | 'unseen' | 'not_landed' | 'no_chat_api';

/** The server may send a line back with other line breaks. */
const oneLine = (text: unknown): string => String(text ?? '').replace(/\s+/g, ' ').trim();
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** Send a line and wait until it shows in the chat. */
export async function postJitsiChatMessage(text: string, waitMs = 8000): Promise<JitsiChatPost> {
  const before = new Set(rawReduxMessages() ?? []);
  if (!sendJitsiChatMessage(text)) return 'no_chat_api';
  if (rawReduxMessages() === null) return 'unseen';
  const deadline = Date.now() + waitMs;
  for (;;) {
    const fresh = (rawReduxMessages() ?? []).filter((m) => !before.has(m) && oneLine(m?.message) === oneLine(text));
    if (fresh.some((m) => m.messageType === 'local')) return 'shown';
    if (Date.now() >= deadline || fresh.some((m) => m.messageType === 'error')) return 'not_landed';
    await sleep(Math.min(150, Math.max(1, deadline - Date.now())));
  }
}
