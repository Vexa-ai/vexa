/**
 * Author and text paired in page order; an entry is emitted once it stops changing.
 *
 * Teams rewrites a caption in place while it refines it, word by word. Emitting each rewrite
 * would be noise, so the last entry is held until it has been still for stabilizeMs, or until a
 * newer entry appears after it, at which point it can no longer change.
 */
import { isSelfDisplayName, isTeamsDisplayNameCandidate } from '../speakers/name-guard.js';
import type { TeamsCaptionEvent, TeamsCaptionSpeakerUnresolvedObservation } from './observations.js';
import type { MatchedAtoms } from './presence.js';
import { teamsCaptionSelectors } from './selectors.js';

/** The caption list re-renders the same rows on scroll; this many emitted entries are remembered. */
export const SEEN_KEYS_MAX = 400;

/** Why an entry is not emitted. */
export type EntryRefusal =
  | TeamsCaptionSpeakerUnresolvedObservation['reason']   // 'author-empty' | 'author-not-name-shaped'
  | 'self';                                              // Teams attributed it to the local participant

export interface EntryReader {
  /** Read the newest entry under the wrapper: emit the held one if this supersedes it, or if it
   *  has been still for stabilizeMs; hold the newest. */
  read(wrapper: Element): void;
  /** Emit the held entry now as stable:false, and hold nothing. */
  flush(): void;
  /** Author and text selectors that matched last, and how many elements the last read found. */
  atoms(): MatchedAtoms & { authors: number; texts: number };
  counters(): { emitted: number; unresolved: number; self: number; lastCaptionAtMs: number | null };
}

/** The entry being refined. One at a time: Teams appends at the end of the list. */
interface HeldEntry { speaker: string; text: string; changedAt: number; emitted: boolean }

export function createEntryReader(opts: {
  selfName?: string;
  stabilizeMs: number;
  onCaption: (event: TeamsCaptionEvent) => void;
  /** An entry was withheld for having no usable speaker. At most one report per stabilizeMs. */
  onUnresolved: (reason: TeamsCaptionSpeakerUnresolvedObservation['reason'], tMs: number) => void;
  now: () => number;
}): EntryReader {
  const { now, stabilizeMs } = opts;
  const atoms: ReturnType<EntryReader['atoms']> = { authorSelector: null, textSelector: null, authors: 0, texts: 0 };
  const counters: ReturnType<EntryReader['counters']> = { emitted: 0, unresolved: 0, self: 0, lastCaptionAtMs: null };
  /** Emitted entries, oldest first. */
  const seen = new Set<string>();
  let held: HeldEntry | null = null;
  let lastUnresolvedAt = 0;

  function emitHeld(stable: boolean): void {
    if (!held || held.emitted) return;
    held.emitted = true;
    const { speaker, text } = held;
    const key = `${speaker}::${text}`;
    if (seen.has(key)) return;
    seen.add(key);
    if (seen.size > SEEN_KEYS_MAX) seen.delete(seen.values().next().value!);
    counters.emitted++;
    counters.lastCaptionAtMs = now();
    opts.onCaption({ speaker, text, tMs: counters.lastCaptionAtMs, stable });
  }

  function stabilize(): void {
    if (held && now() - held.changedAt >= stabilizeMs) emitHeld(true);
  }

  function reportUnresolved(reason: TeamsCaptionSpeakerUnresolvedObservation['reason']): void {
    const tMs = now();
    if (tMs - lastUnresolvedAt < stabilizeMs) return;
    lastUnresolvedAt = tMs;
    counters.unresolved++;
    opts.onUnresolved(reason, tMs);
  }

  return {
    read(wrapper) {
      const authors = firstMatching(wrapper, teamsCaptionSelectors.authors);
      const texts = firstMatching(wrapper, teamsCaptionSelectors.texts);
      atoms.authors = authors?.nodes.length ?? 0;
      atoms.texts = texts?.nodes.length ?? 0;
      if (authors) atoms.authorSelector = authors.sel;
      if (texts) atoms.textSelector = texts.sel;

      const text = lastTextOf(texts);
      if (!text) { stabilize(); return; }
      const speaker = lastTextOf(authors);
      const refusal = refusalFor(speaker, opts.selfName);
      if (refusal === 'self') {
        // The bot's own captions still end the previous speaker's entry.
        counters.self++;
        emitHeld(true);
        held = null;
        return;
      }
      if (refusal) { reportUnresolved(refusal); return; }

      if (held?.speaker === speaker && held.text === text) { stabilize(); return; }
      if (held && !(held.speaker === speaker && continuesFrom(held.text, text))) emitHeld(true);
      held = { speaker, text, changedAt: now(), emitted: false };
    },
    flush() {
      emitHeld(false);
      held = null;
    },
    atoms: () => atoms,
    counters: () => counters,
  };
}

/** May this author become a caption's speaker? The same name guard the speaker watcher uses. */
export function refusalFor(author: string, selfName: string | undefined): EntryRefusal | null {
  if (!author) return 'author-empty';
  if (!isTeamsDisplayNameCandidate(author)) return 'author-not-name-shaped';
  return isSelfDisplayName(author, selfName) ? 'self' : null;
}

/**
 * Is `next` the same utterance as `previous`, further refined? Compared lowercased, without
 * punctuation, whitespace collapsed; either may be the longer one, since refining can shorten.
 */
export function continuesFrom(previous: string, next: string): boolean {
  const a = normalizeForContinuation(previous);
  const b = normalizeForContinuation(next);
  if (!a || !b) return false;
  return b.startsWith(a) || a.startsWith(b);
}

/** Keeps letters and digits of any script, with accents and other marks taken off. */
function normalizeForContinuation(value: string): string {
  return value.normalize('NFKD').toLowerCase().replace(/\p{M}/gu, '').replace(/[^\p{L}\p{N}\s]/gu, '')
    .replace(/\s+/g, ' ').trim();
}

/** The elements matched by the first selector of the list that matches anything under root. */
function firstMatching(root: Element, selectors: string[]): { sel: string; nodes: Element[] } | null {
  for (const sel of selectors) {
    try {
      const nodes = Array.from(root.querySelectorAll(sel));
      if (nodes.length) return { sel, nodes };
    } catch { /* a selector this page's engine rejects matches nothing */ }
  }
  return null;
}

function lastTextOf(matched: { nodes: Element[] } | null): string {
  const nodes = matched?.nodes ?? [];
  return (nodes[nodes.length - 1]?.textContent || '').trim();
}
