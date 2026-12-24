/**
 * The lines this page sent a moment ago, so that the reader can say which line is the bot's own when the page does not
 * mark it.
 */
import { sameWords } from './words.js';

const REMEMBERED_MS = 120_000;
let sent: Array<{ text: string; at: number }> = [];

export function rememberZoomChatSent(text: string): void {
  sent = sent.filter((s) => Date.now() - s.at <= REMEMBERED_MS);
  sent.push({ text, at: Date.now() });
}

/** Whether `text` is a line just sent. Each is claimed once: the same words later are somebody else's. */
export function claimZoomChatSent(text: string): boolean {
  const i = sent.findIndex((s) => Date.now() - s.at <= REMEMBERED_MS && sameWords(s.text, text));
  if (i < 0) return false;
  sent.splice(i, 1);
  return true;
}
