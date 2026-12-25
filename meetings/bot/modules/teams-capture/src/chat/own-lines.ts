/**
 * Whether a line is the bot's own: by how the page draws it, by the words this page just sent, and by its name.
 *
 * Anyone may join under the bot's name, so the name decides only where the page does not say whose line it is.
 */
import { UNKNOWN_SENDER, type TeamsChatLine } from './message.js';
import { fold, normalize } from './text.js';

/** How long a sent text stays the bot's own (ms). */
const SENT_TTL_MS = 120_000;

/** Texts this page just sent, and how many of their lines a name that is not the bot's may still carry. */
const sent = new Map<string, { at: number; claims: number }>();

/** Every send path calls it before the text goes out. */
export function rememberTeamsChatSent(text: string): void {
  const now = Date.now();
  for (const [t, e] of sent) if (now - e.at > SENT_TTL_MS) sent.delete(t);
  const key = normalize(text);
  sent.set(key, { at: now, claims: (sent.get(key)?.claims ?? 0) + 1 });
}

/** Teams adds a word to a guest's name, in the page's language: "Notetaker (Guest)". */
const isNamed = (sender: string, selfName: string): boolean => {
  const self = fold(selfName);
  return !!self && [fold(sender), fold(sender).replace(/\s*\([^)]*\)$/, '')].includes(self);
};

/** Asked once per line: a line under another name uses up one sent text. */
export function isOwnLine(line: TeamsChatLine, selfName: string): boolean {
  if (line.drawnAs === 'own') return true;
  const e = sent.get(line.text);
  const justSent = !!e && Date.now() - e.at <= SENT_TTL_MS;
  const named = isNamed(line.sender, selfName);
  if (line.drawnAs === 'others') return justSent && named;
  if (named) return true;
  if (!e || !justSent) return false;
  if (line.sender === UNKNOWN_SENDER) return true;
  if (e.claims < 1) return false;
  e.claims--;
  return true;
}
