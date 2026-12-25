/**
 * TrackNamer: which person a transport track is.
 *
 * The transport is right about WHEN and never says WHO; the UI is right about WHO and often wrong
 * about WHEN. So the UI is asked its question once per speaker per meeting, under the one
 * condition where it cannot be wrong (see `coincidence.ts`), and the answer is held to the bars
 * in `thresholds.ts`. A track with no proof is not guessed: it publishes as "Speaker A/B/C".
 *
 * Names arrive a few seconds after the speech does. The host repaints what the track already
 * published when `onNamed` fires.
 */
import { speakerInLog } from '@vexa/transcribe-buffer';
import { HINT_LAG_MS } from './thresholds.js';
import { selfIdentity, unnameable, type SelfIdentity } from './human-names.js';
import { Roster } from './roster.js';
import { CoincidenceLedger, type TrackEvidence } from './coincidence.js';
import { earnedName, lastPairing, successorOf, verdictBars, type EarnedName, type NamingSource, type Standing, type VerdictBars } from './verdict.js';
import { TileTestimony } from './tile-testimony.js';
import { SpeakerLabels } from './speaker-labels.js';

/** The name a track carries and how it was reached. */
export interface TrackNaming {
  name: string;
  /** The winner's share of the track's own evidence at acceptance. 1 for an elimination, which
   *  is not a measurement: it is the only remaining possibility. */
  confidence: number;
  source: NamingSource;
  evidence: TrackEvidence[];
  /** When the name was accepted (epoch ms). */
  atMs: number;
  /** The earlier track of the same person, when the source id rotated mid-meeting. */
  successorOf?: string;
}

export interface TrackNamerOptions {
  corroborations?: number;
  minEpisodeMs?: number;
  minShare?: number;
  minOwnerShare?: number;
  settleMs?: number;
  successorMinSupportMs?: number;
  successorEpisodes?: number;
  successorAvgEpisodeMs?: number;
  successorMinShare?: number;
  /** A track's label changed (a name earned, withdrawn, or its letter shifted). The host repaints
   *  everything that track already published. */
  onNamed?: (trackId: string, name: string) => void;
  /** Roster sightings required before elimination may use a name. */
  rosterSightings?: number;
  /** A single episode of at least this much exclusive coincidence corroborates on its own. */
  soloEpisodeMs?: number;
  /** Our own display name. A bot is in every meeting it records and appears in the roster like
   *  any participant. */
  selfName?: string;
  /** Refuse a bare all-lowercase handle as a person's name. Off unless the platform needs it. */
  requireCanonicalDisplayName?: boolean;
  /** Quiet period the roster must show before an elimination is drawn from it. */
  rosterSettleMs?: number;
  /** A naming decision worth recording that publishes nothing, so would otherwise be invisible. */
  onObservation?: (o: TrackNamerObservation) => void;
  log?: (m: string) => void;
}

/** The roster carried a bot of our own family, which switches elimination off for the meeting. */
export interface TrackNamerObservation {
  type: 'bot-family-in-roster';
  name: string;
  stem: string;
  tMs: number;
}

export interface TrackNamerStats {
  tracks: number;
  named: number;
  /** trackId → name → supportMs. */
  evidence: Record<string, Record<string, number>>;
  roster: Record<string, number>;
  /** trackId → "name [source]". */
  how: Record<string, string>;
  /** trackId → the earlier track it succeeded. */
  lineage: Record<string, string>;
  rosterPolluted: string[];
  rosterCoverage: { named: number; participants: number } | null;
}

export class TrackNamer {
  onNamed?: (trackId: string, name: string) => void;
  onObservation?: (o: TrackNamerObservation) => void;

  private readonly self: SelfIdentity;
  private readonly bars: VerdictBars;
  private readonly roster: Roster;
  private readonly ledger: CoincidenceLedger;
  private readonly tiles: TileTestimony;
  private readonly labels: SpeakerLabels;
  private readonly named = new Map<string, TrackNaming>();
  /** name → the first track that earned it. */
  private readonly owner = new Map<string, string>();
  /** Tracks named while the roster was still filling. Published like any other name, but
   *  re-derived on every evaluation and open to change or withdrawal until the roster settles. */
  private readonly provisional = new Set<string>();

  private readonly standing: Standing;
  private readonly requireCanonicalDisplayName: boolean;
  private readonly log: (m: string) => void;
  /** Set during `finish`: successors are decided only then. */
  private finishing = false;

  constructor(opts: TrackNamerOptions = {}) {
    this.self = selfIdentity(opts.selfName);
    this.requireCanonicalDisplayName = opts.requireCanonicalDisplayName ?? false;
    this.bars = verdictBars(opts);
    this.roster = new Roster({
      self: this.self,
      requireCanonicalDisplayName: this.requireCanonicalDisplayName,
      sightings: opts.rosterSightings,
      settleMs: opts.rosterSettleMs,
    });
    this.ledger = new CoincidenceLedger({
      minEpisodeMs: opts.minEpisodeMs,
      settleMs: opts.settleMs,
      onEvidence: (trackId, atMs) => this.evaluate(trackId, atMs),
    });
    this.tiles = new TileTestimony((name) => this.roster.canonicalCase(name));
    this.labels = new SpeakerLabels((trackId) => this.named.has(trackId));
    this.standing = {
      ownerOf: (name) => this.owner.get(name) ?? this.owner.get(this.roster.canonicalCase(name)),
      named: this.named,
      unnamed: () => this.labels.unnamed(),
    };
    this.onNamed = opts.onNamed;
    this.onObservation = opts.onObservation;
    this.log = opts.log ?? (() => { /* silent */ });
  }

  // ── what goes in ──────────────────────────────────────────────────────────────────────────────

  /** The transport says a source became audible or went quiet. */
  setTrackActive(trackId: string, active: boolean, tMs: number): void { this.ledger.setTrackActive(trackId, active, tMs); }

  /** A tile lit (or explicitly went dark). */
  recordHint(name: string, tMs: number, isEnd = false): void {
    if (this.unnameable(name)) return;
    if (!isEnd) this.tiles.record(name, tMs - HINT_LAG_MS);
    this.ledger.paintHint(name, tMs, isEnd);
  }

  /** The platform's own captions attributed speech to `name` at `tMs`. */
  recordCaption(name: string, tMs: number): void {
    if (!this.unnameable(name)) this.ledger.paintCaption(name, tMs);
  }

  /** The roster says this person is in the meeting. Not speaking evidence: it supplies the
   *  canonical casing (already-named tracks are re-rendered under it) and enables elimination. */
  recordRosterName(name: string, tMs?: number): void {
    const newest = this.ledger.newestMs();
    const sighting = this.roster.sight(name, Math.max(tMs ?? newest, newest));
    if (sighting.kind === 'polluted' && sighting.firstTime) this.reportPollution(sighting, tMs ?? newest);
    if (sighting.kind !== 'sighted') return;
    if (tMs !== undefined) this.ledger.noteTime(tMs);
    for (const [trackId, naming] of this.named) {
      const display = this.canonicalCase(naming.name);
      if (display === naming.name) continue;
      naming.name = display;
      if (!this.owner.has(display)) this.owner.set(display, trackId);
      this.log(`track ${trackId} rendered as ${speakerInLog(display)} (roster casing)`);
      this.onNamed?.(trackId, display);
    }
    this.eliminate(tMs ?? this.ledger.integratedUpToMs());
  }

  /** How many participants the capture side saw, and how many of those it could name. */
  recordRosterCoverage(named: number, participants: number, tMs?: number): void {
    this.roster.recordCoverage(named, participants);
    if (tMs !== undefined) this.ledger.noteTime(tMs);
  }

  /** Move the clock. Called on every audio frame; cheap when nothing moved. Provisional names
   *  and elimination are re-tested here, because the roster settling is itself an event. */
  tick(tMs: number): void {
    this.ledger.tick(tMs);
    this.reviewProvisional();
    this.eliminate(this.ledger.newestMs());
  }

  /** End of meeting: integrate everything, decide successors, give the last word on provisional
   *  names. Successors are decided only here, once no earlier track can come back. */
  finish(): void {
    this.finishing = true;
    this.ledger.finish();
    for (const trackId of this.ledger.tracksWithEvidence()) if (!this.named.has(trackId)) this.evaluate(trackId, this.ledger.newestMs());
    this.reviewProvisional();
    this.eliminate(this.ledger.newestMs());
    this.finishing = false;
  }

  // ── what comes out ────────────────────────────────────────────────────────────────────────────

  /** What a turn on this track publishes under right now: the earned name, else its stable
   *  "Speaker A/B/C". */
  labelFor(trackId: string): string {
    const name = this.nameFor(trackId);
    if (name) return name;
    this.noteHeard(trackId);
    return this.labels.labelFor(trackId);
  }

  /** The name this track earned, or null. Never a guess. */
  nameFor(trackId: string): string | null { return this.named.get(trackId)?.name ?? null; }

  /** The name with the account of how it was reached, or null. */
  naming(trackId: string): TrackNaming | null { return this.named.get(trackId) ?? null; }

  /** Register a track in first-heard order (idempotent). */
  noteHeard(trackId: string): void {
    // One more unnamed track changes whether elimination holds.
    if (this.labels.noteHeard(trackId)) this.eliminate(this.ledger.integratedUpToMs());
  }

  /** The roster's casing for a name. Public because every naming path needs one person to read
   *  as one person. */
  canonicalCase(name: string): string { return this.roster.canonicalCase(name); }

  // ── tie-breaks for a span where two tracks were audible (see tile-testimony.ts) ────────────────

  hintLeaderAt(tMs: number, tolMs: number, candidates?: string[]): string | null {
    return this.tiles.leaderAt(tMs, tolMs, candidates);
  }
  litNameAt(tMs: number): string | null { return this.ledger.litNameAt(tMs); }
  hintEvidenceFor(name: string): number { return this.tiles.eventsFor(name); }

  stats(): TrackNamerStats {
    const evidence: TrackNamerStats['evidence'] = {};
    for (const trackId of this.ledger.tracksWithEvidence()) {
      const byName = [...this.ledger.evidenceFor(trackId)!.values()];
      evidence[trackId] = Object.fromEntries(byName.map((e) => [e.name, Math.round(e.supportMs)]));
    }
    const how: Record<string, string> = {};
    const lineage: Record<string, string> = {};
    for (const [trackId, { name, source, successorOf: earlier }] of this.named) {
      how[trackId] = `${name} [${source}]`;
      if (earlier) lineage[trackId] = earlier;
    }
    return {
      tracks: this.labels.count(), named: this.named.size, evidence, roster: this.roster.sightings(), how, lineage,
      rosterPolluted: this.roster.polluted(), rosterCoverage: this.roster.coverage(),
    };
  }

  // ── deciding, in the order it happens ─────────────────────────────────────────────────────────

  /**
   * New evidence landed for this track: can its leading name be believed yet?
   *
   *   unnamed                → successor (end of meeting only), else earned name
   *   named, provisional     → reconsider
   *   named by elimination   → upgrade the record to 'evidence' if it names the same person;
   *                            a different name is logged and the published one kept
   *   named by evidence      → nothing
   */
  private evaluate(trackId: string, atMs: number): void {
    const existing = this.named.get(trackId);
    if (existing && this.provisional.has(trackId)) { this.reconsider(trackId, existing, atMs); return; }
    if (existing?.source === 'evidence') return;
    if (!existing && this.finishing && this.bindSuccessor(trackId, atMs)) return;
    const earned = this.earned(trackId);
    if (!earned) return;
    if (!existing) { this.bindEarned(trackId, earned, atMs); return; }
    if (!this.isSameName(existing, earned)) {
      this.log(`track ${trackId} evidence names ${speakerInLog(earned.lead.name)} but it was already eliminated to ${speakerInLog(existing.name)} — keeping the published name`);
      return;
    }
    existing.source = 'evidence';
    existing.confidence = earned.share;
    existing.evidence = earned.ranked;
    this.log(`track ${trackId} upgraded to [evidence] (${Math.round(earned.lead.supportMs)}ms over ${earned.lead.episodes} episode(s))`);
  }

  /** Re-derive a provisional name: keep it (and freeze it once the roster has settled), repaint
   *  to the person the evidence now names, or withdraw it. */
  private reconsider(trackId: string, existing: TrackNaming, atMs: number): void {
    const earned = this.earned(trackId);
    if (earned && this.isSameName(existing, earned)) {
      existing.confidence = earned.share;
      existing.evidence = earned.ranked;
      if (this.rosterSettled(atMs)) {
        this.provisional.delete(trackId);
        this.log(`track ${trackId} → ${speakerInLog(existing.name)} settled (roster stable, ${Math.round(earned.lead.supportMs)}ms)`);
      }
      return;
    }
    this.withdraw(trackId, earned
      ? `evidence now names ${speakerInLog(earned.lead.name)}`
      : `evidence no longer supports it (roster was still filling when it was accepted)`);
    if (earned) this.bindEarned(trackId, earned, atMs);
    else this.evaluateOthers(trackId, atMs);         // the freed name may be what another track was refused
  }

  /** Take a provisional name back: the track returns to its letter and the name is free for the
   *  track that really owns it. */
  private withdraw(trackId: string, why: string): void {
    const { name } = this.named.get(trackId)!;
    this.named.delete(trackId);
    this.provisional.delete(trackId);
    for (const [owned, holder] of this.owner) if (holder === trackId) this.owner.delete(owned);
    this.log(`track ${trackId} released ${speakerInLog(name)} — ${why}`);
    this.repaintLetters(trackId);
  }

  /** Pair the last unnamed track with the last unclaimed roster name, when `lastPairing` allows. */
  private eliminate(atMs: number): void {
    const pair = lastPairing(this.roster, this.standing, Math.max(atMs, this.ledger.newestMs()), this.ledger.tracksHeard());
    if (pair) this.bind(pair.trackId, pair.name, 'elimination', 1, [], atMs, `the only unnamed track and the only unclaimed roster name`);
  }

  private bindEarned(trackId: string, { lead, ranked, share }: EarnedName, atMs: number): void {
    this.bind(trackId, lead.name, 'evidence', share, ranked, atMs,
      `${Math.round(lead.supportMs)}ms over ${lead.episodes} episode(s), share ${share.toFixed(2)}`);
  }

  /** Bind this track as a later appearance of a person already named, if it is one. */
  private bindSuccessor(trackId: string, atMs: number): boolean {
    const found = successorOf(trackId, this.ledger, this.standing, this.bars, (name) => this.canonicalCase(name));
    if (!found) return false;
    const { predecessor, evidence: { lead, ranked, share } } = found;
    this.bind(trackId, lead.name, 'evidence', share, ranked, atMs,
      `successor of track ${predecessor}; ${Math.round(lead.supportMs)}ms over ${lead.episodes} sustained episode(s), share ${share.toFixed(2)}`,
      predecessor);
    return true;
  }

  /**
   * Attach a name to a track. The single place a name is ever attached.
   *
   * Marks it provisional when earned against an unsettled roster, tells the host, closes up the
   * letters, then re-tests every other unnamed track (a settled name frees their evidence from
   * its bleed) and elimination (a binding can complete the last pairing).
   */
  private bind(
    trackId: string, name: string, source: NamingSource,
    confidence: number, evidence: TrackEvidence[], atMs: number, why: string,
    successorOf?: string,
  ): void {
    const display = this.canonicalCase(name);
    this.named.set(trackId, { name: display, confidence, source, evidence, atMs, ...(successorOf && { successorOf }) });
    if (source === 'evidence' && !successorOf && !this.rosterSettled(atMs)) this.provisional.add(trackId);
    if (!successorOf) {
      this.owner.set(name, trackId);
      this.owner.set(display, trackId);
    }
    this.noteHeard(trackId);
    this.log(`track ${trackId} → ${speakerInLog(display)} [${source}] (${why})`);
    this.onNamed?.(trackId, display);
    this.repaintLetters(trackId);
    this.evaluateOthers(trackId, atMs);
    this.eliminate(atMs);
  }

  // ── small helpers ─────────────────────────────────────────────────────────────────────────────

  private unnameable(name: string): boolean {
    return !name || unnameable(name, this.self, this.requireCanonicalDisplayName);
  }

  private earned(trackId: string): EarnedName | null {
    return earnedName(trackId, this.ledger, this.standing, this.bars);
  }

  private isSameName(naming: TrackNaming, { lead }: EarnedName): boolean {
    return naming.name === this.canonicalCase(lead.name) || naming.name === lead.name;
  }

  private rosterSettled(atMs: number): boolean {
    return this.roster.settled(Math.max(atMs, this.ledger.newestMs()), this.ledger.tracksHeard());
  }

  private reviewProvisional(): void {
    for (const trackId of [...this.provisional]) this.evaluate(trackId, this.ledger.newestMs());
  }

  private evaluateOthers(trackId: string, atMs: number): void {
    for (const other of this.labels.unnamed()) if (other !== trackId && !this.named.has(other)) this.evaluate(other, atMs);
  }

  /** This track gained or lost its letter: tell the host about every letter that shifted. */
  private repaintLetters(trackId: string): void {
    this.labels.release(trackId);
    for (const shifted of this.labels.relabel()) this.onNamed?.(shifted.trackId, shifted.label);
  }

  private reportPollution(sighting: { name: string; botFamily: boolean }, tMs: number): void {
    if (!sighting.botFamily) {
      this.log(`roster carries a name no human can hold — elimination is off for this meeting`);
      return;
    }
    const { name } = sighting;
    const { stem } = this.self;
    this.log(`roster carries ${speakerInLog(name)} from our own bot family — elimination is off for this meeting`);
    this.onObservation?.({ type: 'bot-family-in-roster', name, stem, tMs });
  }
}
