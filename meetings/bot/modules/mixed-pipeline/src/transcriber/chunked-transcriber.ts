/**
 * The mixed lane: one mixed audio stream in, named transcript segments out.
 *
 *   frame ─► AudioRing ─► turn source (where a turn starts and ends)
 *                              │ open / close
 *                              ▼
 *                     one serialized queue ─► ConfirmLoop ─► publish
 *                              ▲                   │
 *                          heartbeat          TurnNaming (who spoke)
 *
 * This file wires the parts, runs the queue and holds the host-facing surface. There is no speaker clustering:
 * the cut comes from a turn source, the name from what the platform shows.
 */

import { LevelCount, VOICE_UNDER_SEND_LEVEL, type HeardLevels } from '@vexa/transcribe-whisper';
import type { HintKind } from '../naming/index.js';
import type { TransportEvent, TurnOpenedEvent } from '../turns/index.js';
import { AudioRing } from './audio-ring.js';
import type { ChunkedTranscriberCallbacks, LaneStats, MissingRange } from './callbacks.js';
import { ConfirmLoop } from './confirm-loop.js';
import { HEARTBEAT_MS, nextAction } from './heartbeat.js';
import { MissedEdge, SILENCE_RMS } from './missed-edge.js';
import { SAMPLE_RATE, readLaneSettings, type LaneSettings } from './settings.js';
import { SpineSwitch } from './spine-switch.js';
import { SttRetry } from './stt-retry.js';
import { TurnNaming } from './turn-naming.js';
import type { OpenItem, QueueItem, Turn } from './turn.js';
import { verdictStart } from './verdict-start.js';
import { WordOwner } from './word-owner.js';

export class ChunkedTranscriber {
  private turn: Turn | null = null;
  private readonly queue: QueueItem[] = [];
  private pumping = false;
  private disposed = false;
  private firstTurnSeen = false;
  private commits = 0;
  private turns = 0;
  private segIds = 0;
  /** Who the platform's verdict names now. */
  private verdict: string | null = null;
  /** When it moved last. Whoever it names next began after that. */
  private verdictMovedMs = -Infinity;
  private stopHeartbeat: () => void = () => {};

  private readonly ring = new AudioRing();
  /** How loud the frames of the mix were: numbers only. */
  private readonly levels = new LevelCount(SAMPLE_RATE, SILENCE_RMS);
  private readonly spine: SpineSwitch;
  private readonly naming: TurnNaming;
  private readonly retry: SttRetry;
  private readonly confirm: ConfirmLoop;
  private readonly missed: MissedEdge;
  private readonly owner: WordOwner;

  private constructor(private readonly cb: ChunkedTranscriberCallbacks, private readonly settings: LaneSettings) {
    const log = (msg: string): void => this.log(msg);
    const now = (): number => this.now();
    this.naming = new TurnNaming(cb, settings, () => this.turn, log);
    this.retry = new SttRetry(cb, now, log);
    this.missed = new MissedEdge(settings);
    this.spine = new SpineSwitch(cb, settings, this.ring, {
      turnOpened: (ev) => { if (!this.disposed) this.openTurn(ev); },
      turnGrown: ({ tMs, trackId }) => {
        if (this.disposed || !this.turn || this.turn.trackId !== trackId) return;
        this.turn.edgeMs = Math.max(this.turn.edgeMs ?? 0, tMs);
      },
      turnClosed: ({ t1, tracks, reason }) => {
        if (this.disposed) return;
        if (this.turn && tracks) this.turn.spanTracks = tracks;
        // The transport's own wait is already in its edges, and at a change of speaker context would be the
        // next one's words.
        this.enqueue({ kind: 'close', t1, contextPadMs: reason === 'silence' ? settings.silenceCloseContextMs : 0 });
      },
      spineMoved: (tMs, reopen) => {
        const at = this.ring.upToLatest(tMs);
        if (!this.turn) return at;
        this.enqueue({ kind: 'close', t1: Math.max(this.turn.t0, at) },
          ...(reopen ? [{ kind: 'open', t0: at, segId: this.nextSegId() } as const] : []));
        return at;
      },
    }, log);
    this.owner = new WordOwner(this.naming.tracks, settings, cb.hintIsVerdict
      ? (from, ms) => this.naming.shownAt(this.ring.timeInCut(from, ms)) : null);
    this.confirm = new ConfirmLoop(cb, settings, this.ring, this.naming, this.retry,
      (segment, windowStart, turnName) => this.owner.split(segment, windowStart, turnName, this.spine.transport), now, log,
      this.levels);
  }

  /** Start a lane: load the cut source and start the heartbeat. */
  static async create(cb: ChunkedTranscriberCallbacks): Promise<ChunkedTranscriber> {
    const lane = new ChunkedTranscriber(cb, readLaneSettings());
    await lane.spine.load();
    lane.startHeartbeat();
    lane.log('ready (segmentation-cut turns, hints-only naming, LocalAgreement-3 confirmation + TTL finalize)');
    return lane;
  }

  // ── what the host feeds ─────────────────────────────────────────────────────

  /** One frame of the mix. */
  feedAudio(pcm: Float32Array, tsMs: number): void {
    if (this.disposed) return;
    this.ring.push(pcm, tsMs);
    this.levels.addFrame(pcm);
    if (!this.turn) this.missed.hear(pcm, tsMs);
    this.recordQuietVoices(tsMs);
    this.spine.onAudio(pcm, tsMs);
    this.naming.tracks.tick(this.ring.latestAudioMs);
    this.spine.checkGrace();
  }

  /** One transport transition: a source became audible or stopped. */
  recordTransportEvent(ev: TransportEvent): void {
    if (this.disposed) return;
    this.naming.tracks.setTrackActive(String(ev.csrc), ev.active, ev.tMs);
    this.spine.onTransportEvent(ev);
  }

  /** The platform lit or unlit a participant's tile. It may name the open turn or a recent one. */
  recordHint(name: string, kind: HintKind, tMs: number, isEnd = false): void {
    if (this.disposed) return;
    this.naming.recordHint(name, kind, tMs, isEnd, this.verdictMoved(name, tMs, isEnd));
  }

  /** When the speaker began to whom the platform's verdict moves with this hint; undefined when it does not move, or
   *  is no verdict. */
  private verdictMoved(name: string, tMs: number, isEnd: boolean): number | undefined {
    const before = this.verdict;
    this.verdict = isEnd ? null : name || before;
    if (!this.cb.hintIsVerdict || !this.verdict || this.verdict === before) return undefined;
    const notBeforeMs = this.verdictMovedMs;
    this.verdictMovedMs = tMs;
    return verdictStart(this.ring, tMs, notBeforeMs, this.settings.dropRms, this.cb.hintCutLagMs ?? this.settings.hintCutLagMs);
  }

  /** The platform's own caption named a speaker: a second naming source for transport tracks. */
  recordCaption(name: string, tMs: number): void {
    if (!this.disposed && name) this.naming.tracks.recordCaption(name, tMs);
  }

  /** A name the roster shows: who is in the room, not who is speaking. */
  recordRosterName(name: string, tMs?: number): void {
    if (!this.disposed && name) this.naming.tracks.recordRosterName(name, tMs);
  }

  /** How much of the roster could be read: participants seen, and of those, named. */
  recordRosterCoverage(named: number, participants: number, tMs?: number): void {
    if (!this.disposed) this.naming.tracks.recordRosterCoverage(named, participants, tMs);
  }

  // ── what the host asks ──────────────────────────────────────────────────────

  stats(): LaneStats {
    return {
      commits: this.commits, turns: this.turns, queued: this.queue.length,
      unresolved: this.naming.unresolvedCount, suppressed: this.confirm.suppressed, binder: this.naming.binder.stats(),
      spine: this.spine.current, contested: this.naming.contestedTurns,
      orphans: this.naming.orphanTurns, orphansContained: this.naming.orphansContained,
      hintSplits: this.owner.hintSplits, fragmentsNamedBySupport: this.naming.fragmentsNamedBySupport,
      tracks: this.naming.tracks.stats(),
      sources: this.spine.health(),
    };
  }

  /** Every stretch of captured audio this lane will never transcribe. */
  missingRanges(): MissingRange[] { return this.retry.missingRanges(); }

  /** How loud the mix was, and how much of it was cut as over silence. */
  audioLevels(): HeardLevels { return this.levels.levels(); }

  /** Quiet stretches with a voice that were never sent and no turn can take in any more; all of them once
   *  `atMs` is undefined. */
  private recordQuietVoices(atMs?: number): void {
    for (const q of this.missed.takeQuietVoices(atMs, this.settings.gapReclaimMaxMs)) {
      this.retry.recordHeard(q.fromMs, q.toMs, VOICE_UNDER_SEND_LEVEL);
    }
  }

  /** Resolves once no turn source has work in flight. For a replay; production never waits on the model. */
  async settled(): Promise<void> { await this.spine.settled(); }

  // ── how the lane ends ───────────────────────────────────────────────────────

  /** Session end: transcribe and publish what is left of the open turn. Resolves after the last words are out.
   *  A window waiting for a retry is sent at once, one time, and recorded as missing when that fails. */
  async dispose(): Promise<void> {
    if (this.disposed) return;
    this.disposed = true;
    this.retry.stopping = true;
    this.stopHeartbeat();
    this.naming.tracks.finish();   // a name earned in the last seconds still repaints
    if (this.pumping) await this.pumpIdle();   // an idle lane sends its last window at once
    await this.pump();
    if (this.pumping) await this.pumpIdle();
    // One at a time: when the host gives up meanwhile, those not sent yet must still be held to be recorded.
    for (let turn = this.retry.takeNext(); turn; turn = this.retry.takeNext()) {
      await this.confirm.pass(turn, true).catch((e: any) => this.log(`retry at stop failed: ${e?.message}`));
    }
    this.recordQuietVoices();
    this.spine.reset();
  }

  /** The host will wait no longer: every window still owed is recorded as missing with `reason`. Idempotent.
   *  Answers that still arrive are published. */
  abandon(reason: string): void {
    if (this.retry.abandoned) return;
    const { turn } = this;
    if (turn) turn.t1 = Math.max(turn.t1, turn.edgeMs ?? 0, this.ring.latestAudioMs);
    this.retry.abandon(reason, turn, this.confirm.confirmedToMs, this.queue.length > 0 ? this.ring.latestAudioMs : null);
  }

  // ── turn edges ──────────────────────────────────────────────────────────────

  private openTurn({ t0, trackId, contested }: TurnOpenedEvent): void {
    const { firstAudioMs } = this.ring;
    if (!this.firstTurnSeen && firstAudioMs !== null && t0 > firstAudioMs && t0 - firstAudioMs <= this.settings.firstTurnReachMs) {
      this.log(`first turn back-extended ${t0 - firstAudioMs}ms to session start`);
      t0 = firstAudioMs;
    }
    this.firstTurnSeen = true;
    this.missed.sourceSpoke();
    if (trackId) this.naming.tracks.noteHeard(trackId);   // fixes the order of Speaker A, B, C
    this.enqueue({ kind: 'open', t0, segId: this.nextSegId(), trackId, contested });
  }

  /** On the transport no open turn means that nobody speaks. */
  private openMissedTurn(): void {
    const due = this.spine.current === 'pyannote' ? this.missed.due() : null;
    if (!due) return;
    this.log(`${Math.round(due.audibleMs / 1000)}s of audible audio with no turn boundary — opening a turn`);
    this.firstTurnSeen = true;
    this.enqueue({ kind: 'open', t0: due.fromMs, segId: this.nextSegId(), assumed: true });
  }

  // ── the heartbeat ───────────────────────────────────────────────────────────

  private startHeartbeat(): void {
    const beat = (): void => this.beat();
    if (this.cb.clock) {
      this.stopHeartbeat = this.cb.clock.setHeartbeat(beat, HEARTBEAT_MS);
    } else {
      const timer = setInterval(beat, HEARTBEAT_MS);
      this.stopHeartbeat = () => clearInterval(timer);
    }
  }

  private beat(): void {
    const { turn } = this;
    const at = this.ring.latestAudioMs;
    const action = nextAction({
      pumping: this.pumping, queued: this.queue.length, retryDue: this.retry.hasDue(), turn, latestAudioMs: at, nowMs: this.now(),
    }, this.settings);
    switch (action) {
      case 'none': return;
      case 'drain': void this.pump(); return;
      case 'tick': this.enqueue({ kind: 'tick' }); return;
      case 'open-missed': this.openMissedTurn(); return;
      case 'drop-noise':
        this.missed.wasNoise();
        this.enqueue({ kind: 'close', t1: at });
        return;
      case 'roll':
        this.enqueue({ kind: 'close', t1: at },
          { kind: 'open', t0: at, segId: this.nextSegId(), trackId: turn!.trackId, contested: turn!.contested });
    }
  }

  // ── the one queue ───────────────────────────────────────────────────────────

  private enqueue(...items: QueueItem[]): void {
    this.queue.push(...items);
    void this.pump();
  }

  /** Apply the queue strictly in order, one speech-to-text call at a time. Once disposed, the open turn closes. */
  private async pump(): Promise<void> {
    if (this.pumping) return;
    this.pumping = true;
    try {
      for (let item = this.queue.shift(); item; item = this.queue.shift()) {
        try {
          await this.apply(item);
        } catch (e: any) {
          this.log(`${item.kind} failed: ${e?.message}`);
        }
      }
      if (this.disposed) {
        // No turn source ends this turn any more: it ends where its audio does.
        if (this.turn) this.confirm.setEnd(this.turn, { kind: 'close', t1: this.turn.edgeMs ?? this.ring.latestAudioMs });
        await this.closeOpenTurn().catch((e: any) => this.log(`turn close failed: ${e?.message}`));
      }
    } finally {
      this.pumping = false;
    }
    if (this.queue.length > 0) void this.pump();   // came in during the closing pass
  }

  private async apply(item: QueueItem): Promise<void> {
    if (item.kind === 'close') {
      if (this.turn) this.confirm.setEnd(this.turn, item);
      await this.closeOpenTurn();
      return;
    }
    if (item.kind === 'open') await this.applyOpen(item);
    else for (const turn of this.retry.takeDue()) await this.confirm.pass(turn, true);
    // With a backlog every tick would send the same, ever longer window: one pass after the last of them, and
    // none when the next item opens or closes a turn.
    const next = this.queue[0];
    if (this.turn && (!next || next.kind === 'tick')) await this.confirm.pass(this.turn, false);
  }

  private async applyOpen(item: OpenItem): Promise<void> {
    this.commits++;
    if (this.turn) await this.closeOpenTurn();   // else the turn is open before the next frame or hint
    this.turn = this.confirm.begin(item, this.turns++);
    this.missed.turnOpened(this.turn.coverFromMs);
    this.retry.takeBackUnsent(this.turn.coverFromMs, VOICE_UNDER_SEND_LEVEL);
    this.naming.turnOpened(this.turn);
  }

  private async closeOpenTurn(): Promise<void> {
    const { turn } = this;
    this.turn = null;
    if (turn) await this.confirm.pass(turn, true);
  }

  private async pumpIdle(): Promise<void> {
    while (this.pumping) await new Promise((done) => setTimeout(done, 50));
  }

  private nextSegId(): string { return `seg_${this.segIds++}`; }
  private now(): number { return this.cb.clock ? this.cb.clock.now() : Date.now(); }
  private log(msg: string): void { this.cb.log?.(`[ChunkedTranscriber] ${msg}`); }
}
