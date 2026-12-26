/**
 * Which lines on screen are new, by their place alone.
 *
 * Teams draws a part of the list and draws a line again when it scrolls back, so a line that was not on screen before
 * may be an old one. What stands below the newest line known is new; what comes into view above it is old. Two lines
 * with the same words stay two lines.
 */
import { UNKNOWN_SENDER, type TeamsChatLine } from './message.js';

export type KnownLine = Pick<TeamsChatLine, 'node' | 'id' | 'sender' | 'text'>;

const KEEP = 400;
const SAME_ELEMENT = 1000;

/** 0 when they are different lines. An element that still shows the same words is the surest sign of the same line. */
function likeness(a: KnownLine, b: KnownLine): number {
  if (a.id && b.id && a.id !== b.id) return 0;
  if (a.node === b.node && (a.text === b.text || a.id === b.id && !!a.id)) return SAME_ELEMENT;
  if (a.id && a.id === b.id) return SAME_ELEMENT;
  const sameSender = a.sender === b.sender || a.sender === UNKNOWN_SENDER || b.sender === UNKNOWN_SENDER;
  return a.text === b.text && sameSender ? 1 : 0;
}

export interface Placed {
  /** Everything known so far, oldest first, with what is on screen put in its place. */
  known: KnownLine[];
  /** Lines that were not known. */
  unseen: Set<TeamsChatLine>;
  /** Those of them that stand below everything known. */
  below: Set<TeamsChatLine>;
}

/** Match the lines on screen with the known ones in order, as many as possible. `atNewest`: the list shows its end. */
export function placeLines(known: KnownLine[], shown: TeamsChatLine[], atNewest: boolean): Placed {
  const n = known.length, m = shown.length;
  const best: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      const like = likeness(known[i], shown[j]);
      best[i][j] = Math.max(best[i + 1][j], best[i][j + 1], like ? like + best[i + 1][j + 1] : 0);
    }
  }
  const merged: KnownLine[] = [];
  const unseen = new Set<TeamsChatLine>();
  let i = 0, j = 0, lastKnown = -1;
  while (i < n && j < m && best[i][j] > 0) {
    const like = likeness(known[i], shown[j]);
    if (like && best[i][j] === like + best[i + 1][j + 1]) {
      merged.push(shown[j]);
      lastKnown = i++; j++;
    } else if (best[i][j] === best[i + 1][j]) merged.push(known[i++]);
    else { unseen.add(shown[j]); merged.push(shown[j++]); }
  }
  const rest = shown.slice(j);
  rest.forEach((l) => unseen.add(l));
  const knownRest = known.slice(i);
  // Below the newest known line; or that line is gone from the page and the list shows its end.
  const isBelow = atNewest || (lastKnown === n - 1 && n > 0);
  merged.push(...(isBelow ? [...knownRest, ...rest] : [...rest, ...knownRest]));
  return {
    known: merged.slice(-KEEP).map(({ node, id, sender, text }) => ({ node, id, sender, text })),
    unseen,
    below: new Set(isBelow ? rest : []),
  };
}
