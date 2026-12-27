/**
 * The rows this path publishes: one stable id per utterance, a draft that becomes confirmed, and
 * the same id re-sent when its text, time or speaker changes.
 *
 * A consumer upserts by `segmentId`. Everything here exists so that one utterance is one row: a
 * draft and its confirmation share the id of the first draft, a late name repaints rows in
 * place, and an unchanged row is not sent twice.
 */
import { ownershipMisfit, type CsrcOwnershipInterval, type OwnershipLog, type OwnershipMisfit } from './ownership.js';
import type { ContestLedger } from './contest-ledger.js';

export interface TeamsCsrcTranscriptSegment {
  csrc: number;
  /** The person's name once earned, else the lane's stable "Speaker A/B". */
  speaker: string;
  /** The lane's turn: `csrc-<id>:<turn>`. */
  sourceKey: string;
  segmentId: string;
  text: string;
  startMs: number;
  endMs: number;
  /** False for a draft; true once confirmed or persisted by the timeout. */
  completed: boolean;
  language?: string;
}

export interface TranscriptRowsOptions {
  labelFor: (csrc: number) => string;
  ownership: OwnershipLog;
  contests: ContestLedger;
  onSegment: (segment: TeamsCsrcTranscriptSegment) => void;
  onRejectedOwnership?: (segment: TeamsCsrcTranscriptSegment, intervals: CsrcOwnershipInterval[], misfit: OwnershipMisfit) => void;
  ownershipLookbackMs: number;
  ownershipSlackMs: number;
  persistTimeoutMs: number;
}

interface Turn {
  csrc: number;
  /** Start of the first audio that reached the turn, and end of the last. */
  audioStartMs: number;
  audioEndMs: number;
  /** Rows the timeout made durable and no confirmation has replaced yet. */
  persisted: Set<string>;
  /** Rows the timeout tried to make durable and ownership refused: not tried again until what the source owned
   *  changes. */
  refused: Set<string>;
}

interface Draft {
  segmentId: string;
  text: string;
  startMs: number;
  language?: string;
}

export class TranscriptRows {
  private readonly turns = new Map<string, Turn>();
  /** The forming text of each turn. */
  private readonly drafts = new Map<string, Draft>();
  /** Every row by id, as it should read; and as it was last sent. */
  private readonly rows = new Map<string, TeamsCsrcTranscriptSegment>();
  private readonly sent = new Map<string, TeamsCsrcTranscriptSegment>();
  private rejected = 0;
  private promoted = 0;

  constructor(private readonly opts: TranscriptRowsOptions) {}

  // ── a turn's life ─────────────────────────────────────────────────────────────────────────────

  /** A turn opened on a lane with audio that starts at `audioStartMs`. */
  openTurn(sourceKey: string, csrc: number, audioStartMs: number): void {
    this.turns.set(sourceKey, { csrc, audioStartMs, audioEndMs: audioStartMs, persisted: new Set(), refused: new Set() });
  }

  /** Audio reached this turn up to `endMs`. No row may claim time after it. */
  noteAudio(sourceKey: string, endMs: number): void { this.turns.get(sourceKey)!.audioEndMs = endMs; }

  /** The source a turn belongs to and the end of its audio; undefined once released. */
  turn(sourceKey: string): Readonly<{ csrc: number; audioEndMs: number }> | undefined { return this.turns.get(sourceKey); }

  /** The turn will not be fed again: forget its draft and bookkeeping. */
  releaseTurn(sourceKey: string): void {
    this.turns.delete(sourceKey);
    this.drafts.delete(sourceKey);
  }

  // ── draft → confirmed ─────────────────────────────────────────────────────────────────────────

  /** The window has forming text for a turn. Published as a draft under the id of the turn's
   *  first draft. Empty text withdraws the draft. A row the timeout already persisted is never
   *  downgraded: it only grows when the new text extends it word for word. */
  draft(sourceKey: string, text: string, startMs: number, language?: string): void {
    const turn = this.turns.get(sourceKey);
    if (!turn) return;
    const first = this.drafts.get(sourceKey) ?? { segmentId: `${sourceKey}:${Math.round(startMs)}`, startMs };
    const draft = { segmentId: first.segmentId, text, startMs: first.startMs, language };
    if (text.trim()) this.drafts.set(sourceKey, draft);
    else this.drafts.delete(sourceKey);
    if (!turn.persisted.has(draft.segmentId)) {
      this.publish(sourceKey, draft, draft.startMs, false);
    } else if (text.trim() && isWordPrefix(this.sent.get(draft.segmentId)?.text ?? '', text)) {
      this.publish(sourceKey, draft, Math.max(draft.startMs, turn.audioEndMs), true);
    }
  }

  /** The window confirmed text. Published under the draft's id and start, so the confirmation
   *  updates the row the draft created. */
  confirm(
    sourceKey: string, windowSegmentId: string, text: string,
    startMs: number, endMs: number, language?: string,
  ): void {
    const draft = this.drafts.get(sourceKey);
    const segmentId = draft?.segmentId ?? windowSegmentId;
    this.drafts.delete(sourceKey);
    this.turns.get(sourceKey)?.persisted.delete(segmentId);
    this.turns.get(sourceKey)?.refused.delete(segmentId);
    this.publish(sourceKey, { segmentId, text, startMs: draft?.startMs ?? startMs, language }, endMs, true);
  }

  /** What a source owned changed: its refused drafts may fit now, and are tried again. */
  ownershipChanged(csrc: number): void {
    for (const turn of this.turns.values()) if (turn.csrc === csrc) turn.refused.clear();
  }

  /** Persist drafts older than `persistTimeoutMs` as completed rows. A draft refused once is not tried again
   *  until what its source owned changes, or its turn confirms it or ends. */
  promoteTimedOutDrafts(nowMs: number): void {
    for (const [sourceKey, draft] of this.drafts) {
      const turn = this.turns.get(sourceKey)!;
      if (turn.persisted.has(draft.segmentId) || turn.refused.has(draft.segmentId)) continue;
      if (nowMs - draft.startMs < this.opts.persistTimeoutMs) continue;
      if (!this.publish(sourceKey, draft, Math.max(draft.startMs, turn.audioEndMs), true)) {
        turn.refused.add(draft.segmentId);
        continue;
      }
      turn.persisted.add(draft.segmentId);
      this.promoted++;
    }
  }

  /** A turn's word times arrived: look again for phrases its rows share with others. */
  refreshContests(sourceKey: string): void {
    for (const row of this.rows.values()) if (row.sourceKey === sourceKey) this.opts.contests.refreshRow(row, this.rows.values());
  }

  // ── names ─────────────────────────────────────────────────────────────────────────────────────

  /** A lane's label changed: re-send its rows under the same ids with the new speaker. */
  repaintSource(csrc: number, speaker: string): void {
    for (const row of this.rows.values()) if (row.csrc === csrc) this.rows.set(row.segmentId, { ...row, speaker });
    this.reconcile();
  }

  /** Completed rows refused because their time did not fit their source. */
  rejectedOwnership(): number { return this.rejected; }

  /** Drafts persisted by the timeout. */
  timeoutPromotions(): number { return this.promoted; }

  // ── the one way out, in order ─────────────────────────────────────────────────────────────────

  /**
   * Publish one row, or refuse it.
   *
   * The end is clipped to the last audio the turn received. A completed row with text must fit
   * what its source owned (`ownershipMisfit`); a refused one is reported, and an ordinary
   * draft under the same id is cleared. Returns whether the row was published.
   */
  private publish(sourceKey: string, row: Draft, endMs: number, completed: boolean): boolean {
    const turn = this.turns.get(sourceKey);
    if (!turn) return false;
    const { opts } = this;
    const { segmentId, text, startMs, language } = row;
    const { csrc, audioStartMs, audioEndMs } = turn;
    const segment = (over: { text: string; endMs: number; completed: boolean }): TeamsCsrcTranscriptSegment =>
      ({ csrc, speaker: opts.labelFor(csrc), sourceKey, segmentId, startMs, language, ...over });
    const end = Math.max(startMs, Math.min(endMs, audioEndMs));

    const owned = opts.ownership.intervalsFor(csrc);
    const misfit = completed && text.trim()
      ? ownershipMisfit(owned, { startMs: audioStartMs, endMs: audioEndMs }, startMs, end, opts.ownershipLookbackMs, opts.ownershipSlackMs)
      : undefined;
    if (misfit) {
      this.rejected++;
      opts.onRejectedOwnership?.(segment({ text, endMs: end, completed }), owned, misfit);
      if (!turn.persisted.has(segmentId)) this.emit(segment({ text: '', endMs: startMs, completed: false }));
      return false;
    }
    this.emit(segment({ text, endMs: end, completed }));
    return true;
  }

  /** Record the row, let the contest ledger look at it, then send what changed. An empty draft
   *  removes the row. */
  private emit(segment: TeamsCsrcTranscriptSegment): void {
    const { segmentId } = segment;
    if (!segment.completed && !segment.text.trim()) {
      const last = this.sent.get(segmentId);
      this.rows.delete(segmentId);
      this.sent.delete(segmentId);
      this.opts.contests.removeRow(segmentId);
      this.opts.onSegment(last ? { ...last, text: '', completed: false } : segment);
      return;
    }
    this.rows.set(segmentId, segment);
    this.opts.contests.refreshRow(segment, this.rows.values());
    this.reconcile();
  }

  /** Send every row that differs from what was last sent under its id. Text is always the
   *  transcription verbatim. */
  private reconcile(): void {
    for (const row of this.rows.values()) {
      const last = this.sent.get(row.segmentId);
      if (last && last.text === row.text && last.speaker === row.speaker && last.completed === row.completed
          && last.startMs === row.startMs && last.endMs === row.endMs && last.language === row.language) continue;
      this.sent.set(row.segmentId, row);
      this.opts.onSegment(row);
    }
  }
}

/** True when `candidateText` starts with every word of `prefixText`, ignoring case and punctuation. */
function isWordPrefix(prefixText: string, candidateText: string): boolean {
  const words = (text: string): string[] => text.toLocaleLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [];
  const candidate = words(candidateText);
  return words(prefixText).every((word, i) => candidate[i] === word);
}
