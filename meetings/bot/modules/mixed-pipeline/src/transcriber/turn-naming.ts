/**
 * Who spoke a turn. Asks the two namers, applies the lane's own caution, and repaints what was already
 * published when a name arrives late.
 *
 *   the turn has a track     the track's name, and nothing else
 *   it has no single owner   one track, if exactly one could own the span; otherwise nobody
 *   the model cut it         the hint namer's best match over the turn's window
 *
 * A name is refused rather than guessed. A turn nobody can be named for is published under its own id, which
 * the host shows as "Speaker".
 */

import { speakerInLog } from '@vexa/transcribe-buffer';
import { ClusterNameBinder, TrackNamer, type HintKind } from '../naming/index.js';
import type { ChunkedTranscriberCallbacks } from './callbacks.js';
import { isRealName, Published } from './published.js';
import { MAX_UNRESOLVED, type LaneSettings } from './settings.js';
import type { Turn } from './turn.js';

/** A short turn (`fragmentMaxMs`) takes the name lit longest over it only if it was lit for at least this long. */
const FRAGMENT_MIN_LIT_MS = 200;

/** A closed turn still published under its own id. */
type UnresolvedTurn = Pick<Turn, 'clusterId' | 't0' | 't1' | 'blockedNames'>;

interface HintMatch { name: string; confidence: number; fromWindow: boolean }

export class TurnNaming {
  readonly binder = new ClusterNameBinder({});
  readonly tracks: TrackNamer;
  readonly published: Published;
  contestedTurns = 0;
  orphanTurns = 0;
  orphansContained = 0;
  fragmentsNamedBySupport = 0;

  /** At most MAX_UNRESOLVED, newest last. */
  private unresolved: UnresolvedTurn[] = [];
  /** The turns each track published under. */
  private readonly turnsOf = new Map<string, Set<string>>();
  /** The turn that closed last: its track, if any, and its end. */
  private lastTrackId: string | undefined;
  private lastEndMs = 0;

  constructor(
    private readonly cb: ChunkedTranscriberCallbacks,
    private readonly settings: LaneSettings,
    private readonly openTurn: () => Turn | null,
    private readonly log: (msg: string) => void,
  ) {
    this.published = new Published(cb, ({ startMs, endMs }, name) => !!cb.hintIsVerdict && this.shownAt((startMs + endMs) / 2) === name);
    this.binder.onLateResolve = (clusterId, name) => this.onHintsChangedName(clusterId, name);
    this.tracks = new TrackNamer({
      selfName: cb.selfName,
      onNamed: (trackId, name) => this.onTrackNamed(trackId, name),
      log: (msg) => cb.log?.(`[track-namer] ${msg}`),
    });
  }

  get unresolvedCount(): number { return this.unresolved.length; }

  turnOpened(turn: Turn): void {
    if (turn.contested) this.contestedTurns++;
    if (turn.trackId) this.rememberTrack(turn.trackId, turn);
  }

  /** May the gap before a turn on `trackId` go with it? Not across a change of speaker: energy in the gap is
   *  then the previous speaker's, and it would be published under the next one's name. */
  mayReclaimGap(trackId: string | undefined): boolean {
    return !trackId || this.lastTrackId === undefined || this.lastTrackId === trackId;
  }

  /** The turn is over, so its name is final. One still unnamed is kept for a later hint. A turn on a track is
   *  not: its name comes with the track's. */
  turnClosed(turn: Turn): void {
    turn.nameLocked = true;
    const ofTransport = !!turn.trackId || !!turn.contested;
    if (ofTransport) this.lastTrackId = turn.trackId;
    this.lastEndMs = Math.max(this.lastEndMs, turn.t1);
    if (ofTransport || !turn.confirmedAny || turn.resolvedName) return;
    if (this.resolve(turn, true) !== turn.clusterId) return;
    this.unresolved.push({ clusterId: turn.clusterId, t0: turn.t0, t1: turn.t1, blockedNames: turn.blockedNames });
    if (this.unresolved.length > MAX_UNRESOLVED) this.unresolved.shift();
  }

  /** Who the platform's hints show as speaking at `tMs`, or null. */
  shownAt(tMs: number): string | null {
    const name = this.binder.nameAt(tMs);
    return name && this.tracks.canonicalCase(name);
  }

  // ── the name of a turn, asked on every pass ─────────────────────────────────

  /** The name `turn` is published under right now. `closing`: its window is complete. */
  resolve(turn: Turn, closing = false): string {
    if (turn.contested || (turn.spanTracks && !turn.trackId)) return this.nameUnowned(turn);
    if (turn.trackId) return turn.resolvedName = this.tracks.labelFor(turn.trackId);
    if (turn.resolvedName && turn.nameLocked) return turn.resolvedName;
    return this.nameByHints(turn, closing);
  }

  /** While the turn is open its window still grows, so the name is looked up again on every pass: a tile lit
   *  at the first instant must not own the whole turn. */
  private nameByHints(turn: Turn, closing: boolean): string {
    const asBefore = turn.resolvedName ?? turn.clusterId;
    const match = this.matchHints(turn, closing);
    if (!match) return asBefore;
    if (match.fromWindow && this.isShortFlip(turn, match.name)) {
      (turn.blockedNames ??= new Set()).add(match.name);
      this.log(`short UI switch held provisional ${turn.clusterId}; ${speakerInLog(match.name)}`);
      return asBefore;
    }
    if (turn.blockedNames?.has(match.name) || match.name === turn.resolvedName) return asBefore;
    if (turn.resolvedName) {
      if (!match.fromWindow || !(match.confidence >= this.settings.reattributeMinConfidence)) return asBefore;
      this.log(`re-attributed ${turn.clusterId}: ${speakerInLog(turn.resolvedName ?? '')} → ${speakerInLog(match.name)} (conf ${match.confidence.toFixed(2)}) over the grown turn window`);
    }
    const isChange = !!turn.resolvedName;
    this.binder.recordClusterVote(turn.clusterId, match.name);
    turn.resolvedName = this.tracks.canonicalCase(match.name);
    if (isChange) this.claim(turn.clusterId, turn.resolvedName);
    return turn.resolvedName;
  }

  private matchHints(turn: Turn, closing: boolean): HintMatch | null {
    // Where the hint is a verdict, the name is looked up over the audio the turn transcribed: a turn opened and
    // closed in one instant still holds seconds of speech. Elsewhere that audio runs on into the next speaker.
    const { clusterId } = turn;
    const window = this.cb.hintIsVerdict
      ? { clusterId, tStartMs: Math.min(turn.t0, turn.coverFromMs), tEndMs: Math.max(turn.t1, turn.lastSubmitEndMs) }
      : { clusterId, tStartMs: turn.t0, tEndMs: turn.t1 };
    // The vote is cast only once the lane's own caution has accepted the name.
    const found = this.binder.resolve(window, { recordVote: false });
    if (found.source !== 'provisional-cluster-id') {
      return { name: found.speakerName, confidence: found.confidence, fromWindow: found.source === 'window-match' };
    }
    // An open turn has barely begun: the previous speaker's tile may still be the one lit longest over it.
    if (!closing || !this.cb.hintIsVerdict || window.tEndMs - window.tStartMs > this.settings.fragmentMaxMs) return null;
    const lit = this.binder.support(window);
    if (!lit[0] || lit[0].supportMs < FRAGMENT_MIN_LIT_MS) return null;
    this.fragmentsNamedBySupport++;
    this.log(`fragment ${clusterId} ${window.tStartMs}..${window.tEndMs} named by support: `
      + lit.map((x) => `${speakerInLog(x.name)}=${Math.round(x.supportMs)}ms`).join(' '));
    return { name: lit[0].name, confidence: lit[0].share, fromWindow: true };
  }

  /** A short turn by a new name right after another speaker. Nothing in the sound confirms it, and a tile that
   *  flips for a moment is more often an echo. Not where the hint is the server's own verdict. */
  private isShortFlip(turn: Turn, name: string): boolean {
    const last = this.published.lastSpeaker;
    if (this.cb.hintIsVerdict || !isRealName(name) || !last || last.name === name) return false;
    const lengthMs = turn.t1 - turn.t0;
    return lengthMs > 0 && lengthMs <= this.settings.shortUiSwitchMaxMs
      && Math.max(0, turn.t0 - last.endMs) <= this.settings.shortUiSwitchGapMs;
  }

  /** A span the transport gave to nobody. When only one track could own it, it is that track's. */
  private nameUnowned(turn: Turn): string {
    const track = this.onlyCandidate(turn);
    if (!track) return turn.clusterId;
    const label = this.tracks.labelFor(track);
    turn.trackId = track;
    turn.resolvedName = label;
    this.rememberTrack(track, turn);
    this.orphansContained++;
    this.log(`orphan ${turn.clusterId} contained by track ${track} → ${speakerInLog(label)}`);
    return label;
  }

  /** Candidates are the tracks audible inside the span or, when there were none, the track of the turn it
   *  directly follows. A turn can close before the transport reports its tracks; unknown is not "none". */
  private onlyCandidate(turn: Turn): string | null {
    if (!turn.orphanCounted) { turn.orphanCounted = true; this.orphanTurns++; }
    if (!turn.spanTracks) return null;
    const candidates = new Set(turn.spanTracks);
    const sinceLastMs = turn.t0 - this.lastEndMs;
    if (candidates.size === 0 && this.lastTrackId && sinceLastMs >= 0 && sinceLastMs <= this.settings.orphanAdjacentMs) {
      candidates.add(this.lastTrackId);
    }
    return candidates.size === 1 ? [...candidates][0] : null;
  }

  // ── a hint arrives ──────────────────────────────────────────────────────────

  /** A tile lit or went dark. It is evidence for tracks and for turns: it may name the open turn or a turn that
   *  closed without a name. `sinceMs`: when that person began to speak, where the platform's verdict moved to them. */
  recordHint(name: string, kind: HintKind, tMs: number, isEnd: boolean, sinceMs?: number): void {
    this.binder.recordHint({ name, tMs, kind, isEnd, sinceMs });
    this.tracks.recordHint(name, tMs, isEnd);
    if (!name) return;
    const turn = this.openTurn();
    if (turn && !turn.resolvedName && (turn.pendingTail.length > 0 || turn.confirmedAny)) this.resolve(turn);
    let matched = this.openTurn()?.resolvedName === name;
    const still = this.unresolved.filter((closed) => {
      const found = this.nameForClosed(closed, name, isEnd ? Infinity : tMs - this.settings.claimWindowMs);
      if (!found) return true;
      this.claim(closed.clusterId, found);
      matched = true;
      return false;
    });
    this.unresolved = still.slice(-MAX_UNRESOLVED);
    if (!isEnd) this.cb.onHintOutcome?.({ name, kind, tMs, outcome: matched ? 'matched' : 'missed' });
  }

  /**
   * The name a closed turn may take now that a hint for `hinted` came: the one its window matches; else, for a
   * turn that ended after `claimFrom`, the one lit for most of it. `hinted` itself only when no tile was lit
   * over the turn: the platform then reported the speaker late. Otherwise whoever's hint came last would win.
   */
  private nameForClosed(turn: UnresolvedTurn, hinted: string, claimFrom: number): string | null {
    const allowed = (name: string): boolean => !turn.blockedNames?.has(name);
    const window = { clusterId: turn.clusterId, tStartMs: turn.t0, tEndMs: turn.t1 };
    const match = this.binder.matchWindow(window);
    if (match && allowed(match.name)) return match.name;
    if (turn.t1 < claimFrom) return null;
    const lit = this.binder.support(window);
    if (lit.length === 0) return allowed(hinted) ? hinted : null;
    const lead = lit.find((candidate) => allowed(candidate.name));
    return lead && lead.share >= this.settings.claimMinShare ? lead.name : null;
  }

  // ── late names ──────────────────────────────────────────────────────────────

  private onTrackNamed(trackId: string, name: string): void {
    for (const clusterId of this.turnsOf.get(trackId) ?? []) this.claim(clusterId, name);
    const turn = this.openTurn();
    if (turn?.trackId !== trackId) return;
    turn.resolvedName = name;
    this.repaintDraft(turn, name);
  }

  /** The hint namer changed its mind about a turn. */
  private onHintsChangedName(clusterId: string, name: string): void {
    const repainted = this.published.rename(clusterId, name);
    if (repainted) this.log(`${clusterId} → ${speakerInLog(name)} (repainted ${repainted} segment(s))`);
    const turn = this.openTurn();
    if (turn?.clusterId === clusterId) this.repaintDraft(turn, name);
  }

  private claim(clusterId: string, rawName: string): void {
    const name = this.tracks.canonicalCase(rawName);
    const repainted = this.published.rename(clusterId, name);
    if (repainted) this.log(`late-box claim ${clusterId} → ${speakerInLog(name)} (${repainted} segment(s))`);
  }

  private repaintDraft(turn: Turn, name: string): void {
    if (turn.pendingTail.length === 0) return;
    if (turn.pendingName && turn.pendingName !== name) this.cb.clearPending(turn.pendingName);
    turn.pendingName = name;
    this.cb.publishPending(name, turn.pendingTail);
  }

  private rememberTrack(trackId: string, turn: Turn): void {
    const turns = this.turnsOf.get(trackId);
    if (turns) turns.add(turn.clusterId);
    else this.turnsOf.set(trackId, new Set([turn.clusterId]));
  }
}
