/**
 * Zoom Web speaker attribution — THE shared implementation.
 *
 * Pure browser code (no Node, no Playwright). Consumed by BOTH:
 *  - the bot: bundled into browser-utils.global.js; Node's startSpeakerPolling
 *    reads window.__vexaZoomSpeakers.getActiveSpeaker() instead of inlining the
 *    DOM read.
 *  - the extension: imported by inpage.ts; labels the mixed tabCapture track
 *    with the current active speaker.
 *
 * Unlike Google Meet (per-participant <audio> elements → per-track vote/lock),
 * Zoom Web exposes only mixed audio (the bot uses PulseAudio; the extension
 * uses chrome.tabCapture). Attribution is therefore TEMPORAL: read who Zoom is
 * currently rendering as the active speaker from the DOM, and label the mixed
 * audio with that name.
 */

export interface ZoomSpeakersOptions {
  /** Local participant display name — never reported as the remote speaker. */
  selfName?: string;
  /** Fired when the active speaker changes (name or null when nobody is active).
   *  Legacy single-track mode (used when remote audio is one mixed track). */
  onSpeakerChange?: (name: string | null) => void;
  /** Per-track naming (multi-channel mode): fired when a track index is mapped/
   *  locked to a participant name via active-speaker voting. */
  onName?: (index: number, name: string) => void;
  /** What the page shows at every poll, before a change is confirmed: who the active-speaker tile names, how many such
   *  tiles have no readable name, and the names of all other tiles, one entry for each. The bot's own tile is in none of
   *  them. Not called for a poll that could not read the page. */
  onScan?: (lit: string[], unnamed: number, tiles: string[]) => void;
  log?: (msg: string) => void;
  /** Poll interval (ms). Default 250 — matches the bot. */
  pollMs?: number;
  /** Votes needed to lock a track→name mapping. Default 2 (matches the bot). */
  lockVotes?: number;
}

export interface ZoomSpeakers {
  /** Current active speaker name, or null. */
  getActiveSpeaker(): string | null;
  /** Multi-channel mode: report that WebRTC track `index` just had audio. The
   *  module correlates this with the active speaker to vote/lock track→name. */
  reportTrackAudio(index: number): void;
  /** Everybody else on the page's tiles, silent people included. Zoom draws only the tiles that fit, so in a
   *  large meeting somebody who never spoke may not be among them. */
  getRoster(): string[];
  /** Locked name for a track, if any. */
  getTrackName(index: number): string | null;
  /** Live forensics — call window.__vexaZoomSpeakers.getState() on a real call
   *  to confirm the selectors match the current Zoom DOM (or find what does). */
  getState(): ZoomSpeakersState;
  destroy(): void;
}

export interface ZoomSpeakersState {
  active: string | null;
  /** Which known container selector currently matches, if any. */
  matchedSelector: string | null;
  /** Per known selector: present in DOM? name read? — to spot stale selectors. */
  probe: Array<{ selector: string; present: boolean; name: string | null }>;
  /** Every name-bearing participant tile: the name we read, the tile's own
   *  class chain (self + nearest ancestors), and whether any class on the tile
   *  or its descendants hints "speaking/active/talking/audio". This is the raw
   *  material to write a robust speaking-tile selector that works in any view. */
  tiles: Array<{ name: string; tileClasses: string[]; speakingHints: string[] }>;
  /** Footer selector currently used to read names. */
  nameFooterSelector: string;
  /** When tiles is empty (stale selectors), a generic DOM survey: elements that
   *  plausibly carry participant names (short text / aria-label on name-ish,
   *  avatar-ish, or video-adjacent nodes) with their classes — the raw material
   *  to derive the current Zoom version's selectors. */
  survey?: Array<{ cls: string; aria: string; text: string }>;
}

// Active-speaker containers (normal view + screen-share view), and the avatar
// footer that holds the name. Verbatim from vexa-bot zoom/web/selectors.ts.
const ACTIVE_CONTAINER_SELECTORS = [
  '.speaker-active-container__video-frame',
  '.speaker-bar-container__video-frame--active',
  // Speaker/main view: Zoom renders exactly one large tile that follows the
  // dominant (actively-speaking) participant — the footer name flips as the turn
  // passes. The wrapper prefix drifts across client builds and view states
  // (single-suspension-container, single-main-container, … — both observed live
  // within ONE meeting), so match the family by the stable "-container__video-frame"
  // leaf scoped to the "single-" prefix rather than pinning one name. The old
  // speaker-active-/speaker-bar- classes above are gone from the DOM; the
  // .video-avatar__avatar-footer name node is a descendant, so nameFromContainer reads it.
  '[class*="single-"][class*="-container__video-frame"]',
];
const NAME_FOOTER_SELECTOR = '.video-avatar__avatar-footer';

export function createZoomSpeakers(opts: ZoomSpeakersOptions = {}): ZoomSpeakers {
  const log = opts.log || (() => { /* silent */ });
  const pollMs = opts.pollMs ?? 250;
  const lockVotes = opts.lockVotes ?? 2;
  let active: string | null = null;
  // Flicker debounce (the obvious attribution fix): Zoom can briefly light another
  // tile for a single ~250ms poll (a cough, a transient sound, a UI repaint).
  // Emitting that as a speaker change fires a wrong hint that can hijack the open
  // turn's name downstream (the binder attributes an unnamed turn to the first hint
  // and sticks). So require a change to HOLD for CONFIRM_POLLS reads before
  // committing it — a single flicker poll is dropped.
  const CONFIRM_POLLS = 2;          // ~2×pollMs ≈ 500ms of stability before a change counts
  let candidate: string | null = null;
  let candidateCount = 0;

  // ── Multi-channel track→name voting (same vote/lock idea as Google Meet's
  //    channel naming) ──────────────────────────────────
  const lastTrackAudio = new Map<number, number>();          // index → ts (ms)
  const votes = new Map<number, Map<string, number>>();      // index → name → count
  const lockedTrack = new Map<number, string>();             // index → locked name
  const nameToTrack = new Map<string, number>();             // name → index (1:1)
  const AUDIO_RECENT_MS = 400;

  // The log says "person 2", never a name: each name gets a number when it is first seen.
  const people = new Map<string, number>();
  function person(name: string): string {
    if (!people.has(name)) people.set(name, people.size + 1);
    return `person ${people.get(name)}`;
  }

  function now(): number { return (globalThis.performance?.now?.() ?? 0) || +new Date(); }

  function voteOnce(): void {
    // Vote only when exactly one track has had recent audio AND there is a
    // single active speaker — that's an unambiguous track↔name correlation.
    if (!active) return;
    const t = now();
    const recent: number[] = [];
    for (const [idx, ts] of lastTrackAudio) if (t - ts <= AUDIO_RECENT_MS) recent.push(idx);
    if (recent.length !== 1) return;
    const index = recent[0];
    if (lockedTrack.has(index)) return;
    if (nameToTrack.has(active) && nameToTrack.get(active) !== index) return; // name already owned

    let m = votes.get(index); if (!m) { m = new Map(); votes.set(index, m); }
    const c = (m.get(active) || 0) + 1; m.set(active, c);
    if (c >= lockVotes) {
      lockedTrack.set(index, active);
      nameToTrack.set(active, index);
      log(`LOCK track ${index} → ${person(active)}`);
      try { opts.onName?.(index, active); } catch { /* consumer error */ }
    }
  }

  function nameFromContainer(container: Element | null): string | null {
    const footer = container?.querySelector(NAME_FOOTER_SELECTOR);
    return footer ? nameFromFooter(footer) : null;
  }

  function isSelf(name: string): boolean {
    return !!opts.selfName && name.toLowerCase() === opts.selfName.replace(/\s+/g, ' ').trim().toLowerCase();
  }

  function nameFromFooter(footer: Element): string | null {
    const span = footer.querySelector('span');
    const raw = (span?.textContent?.trim() || (footer as HTMLElement).innerText?.trim()) || '';
    // Collapse internal whitespace ("Rowan  Blake" → "Rowan Blake") — the binder keys
    // by name, so a whitespace variant would read as a different speaker (its own
    // kind of flicker) and split one person's turns.
    const t = raw.replace(/\s+/g, ' ').trim();
    return t || null;
  }

  function readActiveSpeaker(): string | null {
    for (const sel of ACTIVE_CONTAINER_SELECTORS) {
      const name = nameFromContainer(document.querySelector(sel));
      if (name) {
        if (isSelf(name)) return null;
        return name;
      }
    }
    return null;
  }

  /** The page as it is now, for `onScan`. The large active-speaker tile is a second picture of somebody, so it is no
   *  entry in `tiles`. Containers that name different people are all reported. */
  function readScan(): { lit: string[]; unnamed: number; tiles: string[] } {
    const anyActive = ACTIVE_CONTAINER_SELECTORS.join(',');
    const lit: string[] = [], tiles: string[] = [];
    let unnamed = 0;
    document.querySelectorAll(anyActive).forEach((container) => {
      if (container.parentElement?.closest(anyActive)) return;   // a part of one already read
      const names = Array.from(container.querySelectorAll(NAME_FOOTER_SELECTOR)).map(nameFromFooter);
      if (!names.length) unnamed++;
      for (const name of names) {
        if (!name) unnamed++;
        else if (!isSelf(name)) lit.push(name);
      }
    });
    document.querySelectorAll(NAME_FOOTER_SELECTOR).forEach((footer) => {
      const name = footer.closest(anyActive) ? null : nameFromFooter(footer);
      if (name && !isSelf(name)) tiles.push(name);
    });
    return { lit, unnamed, tiles };
  }

  function reportScan(): void {
    let scan: ReturnType<typeof readScan>;
    try { scan = readScan(); } catch { return; /* DOM in flux: a poll without a scan */ }
    try { opts.onScan?.(scan.lit, scan.unnamed, scan.tiles); } catch { /* consumer error */ }
  }

  // Re-assert the current speaker every ~2s even without a change, so a consumer
  // that started mid-turn (a reconnected WS, a restarted pipeline with an empty
  // name-binder) learns who's talking WITHOUT waiting for the next speaker change.
  // Without this, the opening monologue's turns publish provisionally (seg_N) for
  // the whole first turn. Repeated same-name hints are idempotent at the binder.
  const HEARTBEAT_POLLS = Math.max(1, Math.round(2000 / pollMs));
  let sinceEmit = 0;

  // DIAGNOSTIC (#speaker-split): the active-speaker selectors (.speaker-active-container__…)
  // are the Zoom web-client classes; if Zoom drifts them, readActiveSpeaker() returns null
  // forever and every segment lands as "Speaker". When we go a sustained stretch with NO
  // active speaker, dump getState() forensics (per-selector present/name + every name-footer
  // tile's ancestor classes + "speaking"-hint tokens) so the real lit-tile marker is visible
  // in the bot log. Rate-limited so it prints ~once/6s. Remove with the fix.
  let _diagNullPolls = 0;
  const _DIAG_EVERY = Math.max(1, Math.round(6000 / pollMs));
  function _diagDump(): void {
    try { log('[DIAG] no active speaker — ' + JSON.stringify(loggableState())); } catch { /* never throw */ }
  }

  // One poll cycle: read the lit speaker; emit on change, or periodically re-assert.
  function tick(): void {
    if (opts.onScan) reportScan();
    let name: string | null = null;
    try { name = readActiveSpeaker(); } catch { /* DOM in flux */ return; }
    if (!name && !active) { if (++_diagNullPolls % _DIAG_EVERY === 0) _diagDump(); } else { _diagNullPolls = 0; }
    if (name !== active) {
      // A change must hold for CONFIRM_POLLS consecutive reads before we commit it,
      // so a single flicker poll can't emit a hint (and can't hijack attribution).
      if (name === candidate) candidateCount++; else { candidate = name; candidateCount = 1; }
      if (candidateCount >= CONFIRM_POLLS) {
        if (active) log(`SPEAKER_END: ${person(active)}`);
        active = candidate;
        if (active) log(`SPEAKER_START: ${person(active)}`);
        candidateCount = 0; sinceEmit = 0;
        try { opts.onSpeakerChange?.(active); } catch { /* consumer error */ }
      }
    } else {
      candidate = active; candidateCount = 0;   // back on the committed speaker → drop any pending flicker
      if (active && ++sinceEmit >= HEARTBEAT_POLLS) {
        sinceEmit = 0;
        try { opts.onSpeakerChange?.(active); } catch { /* consumer error */ }
      }
    }
    // Multi-channel: correlate the active speaker with the track that's audible.
    if (opts.onName) { try { voteOnce(); } catch { /* ignore */ } }
  }
  tick();                              // read the current speaker NOW, don't wait a full pollMs
  const timer = setInterval(tick, pollMs);

  const HINT_RE = /speak|talk|active|audio|volume|voice/i;

  function getState(): ZoomSpeakersState {
    const probe = ACTIVE_CONTAINER_SELECTORS.map(selector => {
      const el = document.querySelector(selector);
      return { selector, present: !!el, name: nameFromContainer(el) };
    });
    const matched = probe.find(p => p.name)?.selector || null;

    // For every name footer in the DOM, walk up a few ancestors collecting class
    // names, and flag any class (self or descendant) hinting "speaking". This
    // reveals which tile class marks the active speaker — robust across views.
    const tiles: ZoomSpeakersState['tiles'] = [];
    const footers = document.querySelectorAll(NAME_FOOTER_SELECTOR);
    for (let i = 0; i < footers.length && tiles.length < 30; i++) {
      const footer = footers[i] as HTMLElement;
      const name = (footer.querySelector('span')?.textContent?.trim() || footer.innerText?.trim() || '');
      if (!name) continue;
      const tileClasses: string[] = [];
      let cur: HTMLElement | null = footer;
      for (let up = 0; up < 5 && cur; up++) { if (cur.className) tileClasses.push(String(cur.className)); cur = cur.parentElement; }
      const speakingHints: string[] = [];
      const scope = footer.closest('[class*="video"],[class*="participant"],[class*="tile"]') || footer.parentElement || footer;
      scope.querySelectorAll('[class]').forEach(el => {
        const c = String((el as HTMLElement).className);
        if (HINT_RE.test(c)) c.split(/\s+/).forEach(tok => { if (HINT_RE.test(tok) && !speakingHints.includes(tok)) speakingHints.push(tok); });
      });
      tiles.push({ name, tileClasses, speakingHints });
    }
    // Selector self-discovery material: when the known footer selector matches
    // nothing, sweep name-ish/avatar-ish/video-adjacent nodes carrying short
    // text or aria-labels. Short strings only (names), never paragraphs.
    let survey: ZoomSpeakersState['survey'];
    if (tiles.length === 0) {
      survey = [];
      const seen = new Set<string>();
      const sweep = document.querySelectorAll(
        '[class*="name"],[class*="avatar"],[class*="footer"],[class*="participant"],[class*="tile"],[aria-label]');
      for (let i = 0; i < sweep.length && survey.length < 25; i++) {
        const el = sweep[i] as HTMLElement;
        const aria = (el.getAttribute('aria-label') || '').slice(0, 60);
        // Own text only (not descendants') so we find the leaf carrying the name.
        let own = '';
        for (const n of Array.from(el.childNodes)) if (n.nodeType === 3) own += (n.textContent || '');
        own = own.trim();
        const text = own && own.length <= 40 ? own : '';
        if (!text && !aria) continue;
        const key = `${el.className}|${text}|${aria}`;
        if (seen.has(key)) continue;
        seen.add(key);
        survey.push({ cls: String(el.className).slice(0, 120), aria, text });
      }
    }
    return { active, matchedSelector: matched, probe, tiles, nameFooterSelector: NAME_FOOTER_SELECTOR, survey };
  }

  /** getState() without anything the page shows about people: names by number, survey texts by length. */
  function loggableState() {
    const s = getState();
    return {
      ...s,
      active: s.active && person(s.active),
      probe: s.probe.map((p) => ({ ...p, name: p.name && person(p.name) })),
      tiles: s.tiles.map((tile) => ({ ...tile, name: person(tile.name) })),
      survey: s.survey?.map((n) => ({ cls: n.cls, aria: n.aria.length, text: n.text.length })),
    };
  }

  return {
    getActiveSpeaker(): string | null { return active; },
    reportTrackAudio(index: number): void { lastTrackAudio.set(index, now()); },
    getTrackName(index: number): string | null { return lockedTrack.get(index) ?? null; },
    getRoster(): string[] {
      const names = new Set<string>();
      document.querySelectorAll(NAME_FOOTER_SELECTOR).forEach((footer) => {
        const name = nameFromFooter(footer);
        if (name && !isSelf(name)) names.add(name);
      });
      return [...names];
    },
    getState,
    destroy(): void { clearInterval(timer); },
  };
}
