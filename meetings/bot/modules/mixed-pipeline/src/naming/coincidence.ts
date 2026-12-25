/**
 * The evidence a name is earned from: time during which exactly one track was audible while
 * exactly one name was lit.
 *
 * Anything else contributes nothing: two tiles lit, two sources audible, a name lit while nobody
 * is audible. Not a weaker vote: nothing. That is the one condition under which the UI cannot be
 * wrong about who a track is.
 */
import {
  CAPTION_LAG_MS, CAPTION_WINDOW_MS, HINT_GRACE_MS, HINT_LAG_MS, RETENTION_MS,
  TRACK_NAME_MIN_EPISODE_MS, TRACK_NAME_SETTLE_MS,
} from './thresholds.js';

export type NameEvidenceKind = 'dom' | 'caption';

/** What one track has accumulated for one name. */
export interface TrackEvidence {
  name: string;
  /** Exclusive-coincidence time, ms. */
  supportMs: number;
  /** Separate episodes contributing that time. */
  episodes: number;
  kinds: NameEvidenceKind[];
}

/** When a track was first heard and last went quiet. Kept for the whole meeting, after its spans
 *  are pruned, because succession is decided from these. */
export interface TrackEpoch {
  firstSeenMs: number;
  lastEndedMs?: number;
  active: boolean;
}

export interface CoincidenceLedgerOptions {
  minEpisodeMs?: number;
  settleMs?: number;
  /** An episode was credited to this track; its name may now be decidable. */
  onEvidence: (trackId: string, atMs: number) => void;
}

/** `open` while the transport has not said the track went quiet; its `end` is then the most an open span counts. */
interface Span { start: number; end: number; kind?: NameEvidenceKind; open?: boolean }

/** The longest an audible track counts without the transport saying it went quiet: an off event that never comes
 *  (the page's sensor gone with its page) must not hold the track audible for the rest of the meeting. */
const OPEN_SPAN_MAX_MS = 60_000;
interface Episode { trackId: string; name: string; start: number }

const listOf = (spans: Map<string, Span[]>, key: string): Span[] => {
  let list = spans.get(key);
  if (!list) spans.set(key, list = []);
  return list;
};
const covers = (list: Span[], tMs: number): Span | undefined => list.find((s) => s.start <= tMs && tMs < s.end);

/**
 * Two sets of intervals (audible per track, lit per name) and a sweep that credits their
 * exclusive coincidence.
 *
 * The sweep runs only up to `newest - settleMs`, so a signal that arrives late still lands on
 * the span it describes. It starts at the earliest instant any signal described, not at the
 * first tick, so a ledger first ticked late keeps the meeting's opening evidence.
 */
export class CoincidenceLedger {
  private readonly minEpisodeMs: number;
  private readonly settleMs: number;

  /** When each track was audible, and when each name was lit. */
  private readonly trackSpans = new Map<string, Span[]>();
  private readonly nameSpans = new Map<string, Span[]>();
  private readonly epochs = new Map<string, TrackEpoch>();
  /** trackId → name → what it has accumulated. */
  private readonly evidence = new Map<string, Map<string, TrackEvidence>>();

  private newest = 0;
  private upTo = 0;
  /** The earliest instant any signal described: where the sweep starts. */
  private origin: number | null = null;
  private episode: Episode | null = null;

  constructor(private readonly opts: CoincidenceLedgerOptions) {
    this.minEpisodeMs = opts.minEpisodeMs ?? TRACK_NAME_MIN_EPISODE_MS;
    this.settleMs = opts.settleMs ?? TRACK_NAME_SETTLE_MS;
  }

  // ── what the two sides said ───────────────────────────────────────────────────────────────────

  /** The transport says a source became audible or went quiet. A source that is still audible counts
   *  as audible in every slice the sweep reaches before it goes quiet. */
  setTrackActive(trackId: string, active: boolean, tMs: number): void {
    this.noteTime(tMs);
    this.noteOrigin(tMs);
    const epoch = this.epochs.get(trackId);
    if (epoch) epoch.active = active;
    else this.epochs.set(trackId, { firstSeenMs: tMs, active });
    const spans = listOf(this.trackSpans, trackId);
    const last = spans[spans.length - 1];
    if (active) {
      if (last && last.end >= tMs) return;                 // still inside the last span
      spans.push({ start: tMs, end: tMs + OPEN_SPAN_MAX_MS, open: true });   // audible until the transport says it went quiet
      return;
    }
    const seen = this.epochs.get(trackId)!;
    seen.lastEndedMs = Math.max(seen.lastEndedMs ?? -Infinity, tMs);
    if (last?.open) {
      last.open = false;
      last.end = Math.max(last.start, Math.min(last.end, tMs));
    } else if (last && last.end <= tMs) last.end = tMs;
  }

  /** A tile lit (or explicitly went dark). Painted `HINT_LAG_MS` earlier; a tile with no end
   *  stays lit for `HINT_GRACE_MS`. */
  paintHint(name: string, tMs: number, isEnd: boolean): void {
    this.noteTime(tMs);
    const at = tMs - HINT_LAG_MS;
    this.noteOrigin(at);
    if (!isEnd) { this.paint(name, at, at + HINT_GRACE_MS, 'dom'); return; }
    const spans = listOf(this.nameSpans, name);
    const last = spans[spans.length - 1];
    if (last && last.end > at) last.end = Math.max(at, last.start);
  }

  /** A caption named its author. It describes the speech before its timestamp, so it paints
   *  backwards over `CAPTION_WINDOW_MS`. */
  paintCaption(name: string, tMs: number): void {
    this.noteTime(tMs);
    const to = tMs - CAPTION_LAG_MS;
    this.noteOrigin(to - CAPTION_WINDOW_MS);
    this.paint(name, to - CAPTION_WINDOW_MS, to, 'caption');
  }

  /** Something happened at `tMs`: evidence is integrated up to `settleMs` before the newest. */
  noteTime(tMs: number): void {
    this.newest = Math.max(this.newest, tMs);
  }

  // ── the sweep ─────────────────────────────────────────────────────────────────────────────────

  /** Move the clock and integrate up to `tMs - settleMs`. Cheap when nothing moved. */
  tick(tMs: number): void {
    this.noteTime(tMs);
    this.advance(this.newest - this.settleMs);
  }

  /** Integrate everything, ignoring the settle delay. End of meeting only. */
  finish(): void { this.advance(this.newest); }

  // ── what was learned ──────────────────────────────────────────────────────────────────────────

  /** Everything this track has accumulated, by name. */
  evidenceFor(trackId: string): ReadonlyMap<string, TrackEvidence> | undefined { return this.evidence.get(trackId); }

  /** Total time credited to the names `matches` accepts, across all tracks or only those in `among`. */
  supportFor(matches: (name: string) => boolean, among?: ReadonlySet<string>): number {
    let total = 0;
    for (const [trackId, byName] of this.evidence) {
      if (among && !among.has(trackId)) continue;
      for (const e of byName.values()) if (matches(e.name)) total += e.supportMs;
    }
    return total;
  }

  /** Tracks that have any evidence at all. */
  tracksWithEvidence(): string[] { return [...this.evidence.keys()]; }

  epoch(trackId: string): TrackEpoch | undefined { return this.epochs.get(trackId); }

  /** How many distinct tracks the transport has carried. */
  tracksHeard(): number { return this.epochs.size; }

  /** The one name lit at this instant, or null when none or several were. */
  litNameAt(tMs: number): string | null {
    let found: string | null = null;
    for (const [name, spans] of this.nameSpans) {
      if (!covers(spans, tMs)) continue;
      if (found !== null) return null;
      found = name;
    }
    return found;
  }

  /** The newest instant any signal described. */
  newestMs(): number { return this.newest; }

  /** How far the sweep has integrated. */
  integratedUpToMs(): number { return this.upTo; }

  // ── helpers, in the order the sweep calls them ────────────────────────────────────────────────

  private noteOrigin(tMs: number): void {
    if (this.origin === null || tMs < this.origin) this.origin = tMs;
  }

  /** Light a name over [from, to], extending its last span when they touch. */
  private paint(name: string, from: number, to: number, kind: NameEvidenceKind): void {
    const spans = listOf(this.nameSpans, name);
    const last = spans[spans.length - 1];
    if (last && last.end >= from) last.end = Math.max(last.end, to);
    else spans.push({ start: from, end: to, kind });
  }

  /** Sweep [upTo, horizon], cutting at every interval edge, then drop intervals past retention. */
  private advance(horizon: number): void {
    if (this.upTo === 0) this.upTo = this.origin ?? horizon;
    if (!(horizon > this.upTo)) return;
    const edges = new Set<number>([horizon]);
    for (const spans of [...this.trackSpans.values(), ...this.nameSpans.values()]) {
      for (const { start, end } of spans) for (const t of [start, end]) if (t > this.upTo && t <= horizon) edges.add(t);
    }
    let from = this.upTo;
    for (const to of [...edges].sort((a, b) => a - b)) {
      this.integrate(from, to);
      from = to;
    }
    this.upTo = horizon;
    this.prune(horizon - RETENTION_MS);
  }

  /** One slice with no edge inside it: open, extend or close the running episode. */
  private integrate(fromMs: number, toMs: number): void {
    const mid = (fromMs + toMs) / 2;
    const track = this.only(this.trackSpans, mid);
    const name = this.only(this.nameSpans, mid);
    const pair = track.key !== null && name.key !== null ? { trackId: track.key, name: name.key } : null;
    const running = this.episode;
    if (running && (running.trackId !== pair?.trackId || running.name !== pair.name)) {
      this.commit(running, fromMs, name.last?.kind ?? 'dom');
      this.episode = null;
    }
    if (pair && !this.episode) this.episode = { ...pair, start: fromMs };
  }

  /** The key whose span covers this instant, or null when none or several do; and the last span found. */
  private only(spans: Map<string, Span[]>, tMs: number): { key: string | null; last?: Span } {
    let key: string | null = null;
    let last: Span | undefined;
    for (const [k, list] of spans) {
      const span = covers(list, tMs);
      if (!span) continue;
      if (last) return { key: null, last: span };
      key = k;
      last = span;
    }
    return { key, last };
  }

  /** Credit a closed episode. One shorter than `minEpisodeMs` is a lag artefact and is dropped. */
  private commit(episode: Episode, endMs: number, kind: NameEvidenceKind): void {
    const ms = endMs - episode.start;
    if (ms < this.minEpisodeMs) return;
    let byName = this.evidence.get(episode.trackId);
    if (!byName) this.evidence.set(episode.trackId, byName = new Map());
    let e = byName.get(episode.name);
    if (!e) byName.set(episode.name, e = { name: episode.name, supportMs: 0, episodes: 0, kinds: [] });
    e.supportMs += ms;
    e.episodes += 1;
    if (!e.kinds.includes(kind)) e.kinds.push(kind);
    this.opts.onEvidence(episode.trackId, endMs);
  }

  private prune(beforeMs: number): void {
    if (beforeMs <= 0) return;
    for (const spans of [this.trackSpans, this.nameSpans]) {
      for (const [key, list] of spans) if (list.some((s) => s.end < beforeMs)) spans.set(key, list.filter((s) => s.end >= beforeMs));
    }
  }
}
