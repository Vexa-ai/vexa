/**
 * Whether captions are there: unknown, active, lost, absent, and back.
 *
 * Each change is reported once, not once per poll. The poll never stops, so captions switched on
 * late, or coming back after a loss, are picked up without anyone asking.
 */
import type { TeamsCaptionObservation } from './observations.js';
import { teamsCaptionSelectors } from './selectors.js';

export type CaptionPresence = 'unknown' | 'active' | 'lost' | 'absent';

/** The author and text selectors that matched, for the activation report. */
export interface MatchedAtoms {
  authorSelector: string | null;
  textSelector: string | null;
}

/**
 * The transitions, and what each reports:
 *
 *   unknown ── wrapper found ──────────────▶ active    captions-active
 *   active  ── another wrapper selector ───▶ active    captions-active
 *   unknown ── absentAfterMs, no wrapper ──▶ absent    captions-absent
 *   absent  ── wrapper found ──────────────▶ active    captions-recovered
 *   active  ── wrapper gone ───────────────▶ lost      captions-lost
 *   lost    ── wrapper found ──────────────▶ active    captions-recovered
 */
export interface PresenceTracker {
  /** The wrapper is there, matched by this selector. */
  found(selector: string, atoms: MatchedAtoms): void;
  /** No wrapper matches. When that is a change, `close` runs before it is reported: it ends the
   *  held entry, which can no longer settle, and returns how many captions were emitted. */
  missing(close: () => number): void;
  state(): CaptionPresence;
  /** The wrapper selector that matched, or null if none ever has. */
  wrapperSelector(): string | null;
  losses(): number;
  recoveries(): number;
}

export function createPresenceTracker(opts: {
  absentAfterMs: number;
  deliver: (observation: TeamsCaptionObservation) => void;
  log: (msg: string) => void;
  now: () => number;
}): PresenceTracker {
  const { deliver, log, now } = opts;
  const startedAt = now();
  let state: CaptionPresence = 'unknown';
  let wrapperSelector: string | null = null;
  let losses = 0;
  let recoveries = 0;

  return {
    found(selector, { authorSelector, textSelector }) {
      if (state === 'active' && wrapperSelector === selector) return;
      const recovered = state === 'lost' || state === 'absent';
      if (recovered) recoveries++;
      state = 'active';
      wrapperSelector = selector;
      const type = recovered ? 'captions-recovered' : 'captions-active';
      deliver({
        type, platform: 'teams', signal: 'closed-caption', wrapperSelector, authorSelector, textSelector, losses, tMs: now(),
      });
      log(`[TeamsCaptions] ${type} wrapper=${selector} `
        + `author=${authorSelector ?? '(none yet)'} text=${textSelector ?? '(none yet)'} losses=${losses}`);
    },

    missing(close) {
      if (state === 'active') {
        state = 'lost';
        losses++;
        const emitted = close();
        deliver({
          type: 'captions-lost', platform: 'teams', signal: 'closed-caption', reason: 'renderer-lost',
          candidates: wrapperCandidateCounts(), emitted, tMs: now(),
        });
        log(`[TeamsCaptions] captions-lost after ${emitted} caption(s) — the caption source `
          + 'went quiet; the voice-level-outline watcher is unaffected and the poll keeps trying');
      } else if (state === 'unknown' && now() - startedAt >= opts.absentAfterMs) {
        state = 'absent';
        close();
        deliver({
          type: 'captions-absent', platform: 'teams', signal: 'closed-caption', reason: 'renderer-missing',
          candidates: wrapperCandidateCounts(), tMs: now(),
        });
        log('[TeamsCaptions] captions-absent reason=renderer-missing — no caption renderer matched; '
          + 'either captions never came on in this meeting or every candidate selector is stale');
      }
    },

    state: () => state,
    wrapperSelector: () => wrapperSelector,
    losses: () => losses,
    recoveries: () => recoveries,
  };
}

/** The first wrapper selector that matches, with the element. */
export function findWrapper(root: ParentNode = document): { element: Element; selector: string } | null {
  for (const selector of teamsCaptionSelectors.wrappers) {
    try {
      const element = root.querySelector(selector);
      if (element) return { element, selector };
    } catch { /* a selector this page's engine rejects matches nothing */ }
  }
  return null;
}

/** How many elements each wrapper selector matches; what a loss or an absence report carries. */
export function wrapperCandidateCounts(root: ParentNode = document): Array<{ sel: string; count: number }> {
  return teamsCaptionSelectors.wrappers.map((sel) => {
    try { return { sel, count: root.querySelectorAll(sel).length }; } catch { return { sel, count: 0 }; }
  });
}
