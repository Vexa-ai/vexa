/**
 * createTeamsCaptions: poll the caption renderer and emit each caption entry once it has settled.
 *
 * When live captions are on, Teams itself attributes each utterance to a named participant. This
 * reader reports that as a second view of who spoke. It is diagnostic: its events feed neither
 * the transcript nor the naming of speakers, and the speaker watcher runs whether captions work
 * or not. It reads only; switching captions on is done by whoever drives the page.
 */
import { createEntryReader } from './entries.js';
import type { TeamsCaptionEvent, TeamsCaptionObservation, TeamsCaptionsHealth } from './observations.js';
import { createPresenceTracker, findWrapper } from './presence.js';

export interface TeamsCaptionsOptions {
  /** Every settled caption entry. A consumer that throws does not stop the reader; the throw is logged. */
  onCaption: (event: TeamsCaptionEvent) => void;
  /** Availability changes and withheld entries. Never turn one into a name. */
  onObservation?: (observation: TeamsCaptionObservation) => void;
  log?: (msg: string) => void;
  /** The local participant's display name; captions attributed to it are dropped. */
  selfName?: string;
  /** How long an entry must stop changing before it is emitted (ms). Default 900. */
  stabilizeMs?: number;
  /** How often the page is scanned (ms). Default 250. A poll, because the caption list drops mutations. */
  pollMs?: number;
  /** How long to wait before concluding there are no captions (ms). Default 30000: the renderer
   *  appears only once someone has spoken. */
  absentAfterMs?: number;
  /** The clock, so settling can be tested without waiting. */
  now?: () => number;
}

export interface TeamsCaptions {
  /** Coverage and liveness; callers show it, never act on it. */
  health(): TeamsCaptionsHealth;
  /** Run one scan now; what the poll does, callable from a test. */
  scanNow(): void;
  /** Stop. An entry still being refined is emitted as stable:false, so the last caption is kept. */
  destroy(): void;
}

export function createTeamsCaptions(opts: TeamsCaptionsOptions): TeamsCaptions {
  const log = opts.log || (() => {});
  const now = opts.now ?? (() => Date.now());
  let destroyed = false;

  function deliver(observation: TeamsCaptionObservation): void {
    try {
      opts.onObservation?.(observation);
    } catch {
      log(`[TeamsCaptions] observation-delivery-failed type=${observation.type}`);
    }
  }

  const presence = createPresenceTracker({ absentAfterMs: opts.absentAfterMs ?? 30_000, deliver, log, now });
  const entries = createEntryReader({
    selfName: opts.selfName,
    stabilizeMs: opts.stabilizeMs ?? 900,
    onCaption(event) {
      log(`💬 [TeamsCaptions] ${event.stable ? 'CAPTION' : 'CAPTION_PARTIAL'} ${event.speaker}: ${event.text.length} characters`);
      try {
        opts.onCaption(event);
      } catch {
        log('[TeamsCaptions] caption-delivery-failed');
      }
    },
    onUnresolved(reason, tMs) {
      deliver({ type: 'caption-speaker-unresolved', platform: 'teams', signal: 'closed-caption', reason, tMs });
      log(`[TeamsCaptions] caption-speaker-unresolved reason=${reason} — entry WITHHELD (no name is invented)`);
    },
    now,
  });

  /** One scan: is the renderer there; if so read its newest entry. The atoms are read before the
   *  activation is reported, so the report names the selectors that matched. */
  function scan(): void {
    if (destroyed) return;
    const found = findWrapper();
    renderer.watch(found?.element ?? null);
    if (!found) {
      presence.missing(() => { entries.flush(); return entries.counters().emitted; });
      return;
    }
    entries.read(found.element);
    presence.found(found.selector, entries.atoms());
  }
  const safeScan = (): void => { try { scan(); } catch { /* one failed scan never stops the next */ } };

  const renderer = observeRenderer(safeScan);
  scan();
  const poll = setInterval(safeScan, opts.pollMs ?? 250);

  return {
    health(): TeamsCaptionsHealth {
      const { authors, texts } = entries.atoms();
      return {
        present: presence.state() === 'active',
        losses: presence.losses(),
        recoveries: presence.recoveries(),
        wrapperSelector: presence.wrapperSelector(),
        authors,
        texts,
        ...entries.counters(),
      };
    },
    scanNow: safeScan,
    destroy(): void {
      if (destroyed) return;
      destroyed = true;
      clearInterval(poll);
      renderer.watch(null);
      entries.flush();
    },
  };
}

/** Calls `changed` when the watched renderer changes, between two polls. Where the page has no
 *  MutationObserver or refuses the element, the poll alone does the work. */
function observeRenderer(changed: () => void): { watch(wrapper: Element | null): void } {
  let observer: MutationObserver | null = null;
  try { observer = new MutationObserver(changed); } catch { /* the poll still runs */ }
  let watched: Element | null = null;
  return {
    watch(wrapper) {
      if (wrapper === watched) return;
      watched = wrapper;
      observer?.disconnect();
      if (!wrapper) return;
      try {
        observer?.observe(wrapper, { childList: true, subtree: true, characterData: true });
      } catch { /* the poll still runs */ }
    },
  };
}
