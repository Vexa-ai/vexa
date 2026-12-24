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
import { heardRow, ownText, type HeardRow, type MixLoudness, type Sounding, type TimedWord } from './doubled-words.js';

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
  /** When each source sounded, and how loud the mix was: what decides whose words a row holds. */
  sounding: Sounding;
  mix: MixLoudness;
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
  /** The words of the turn's latest transcription results, with their times. */
  answers: TimedWord[][];
}

/** Results of one turn kept for word times: a row is confirmed from one of the last few. */
const ANSWERS_KEPT = 8;
/** Rows this close in time can hold the same sound. */
const NEIGHBOUR_MS = 2000;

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
  /** Completed rows with the time of each word, by id. */
  private readonly heard = new Map<string, HeardRow>();
  private readonly sent = new Map<string, TeamsCsrcTranscriptSegment>();
  /** Rows refused and not published since, by id. */
  private readonly refused = new Set<string>();
  private promoted = 0;

  constructor(private readonly opts: TranscriptRowsOptions) {}

  // ── a turn's life ─────────────────────────────────────────────────────────────────────────────

  /** A turn opened on a lane with audio that starts at `audioStartMs`. */
  openTurn(sourceKey: string, csrc: number, audioStartMs: number): void {
    this.turns.set(sourceKey, { csrc, audioStartMs, audioEndMs: audioStartMs, persisted: new Set(), answers: [] });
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
    } else if (text.trim() && isWordPrefix(this.rows.get(draft.segmentId)?.text ?? '', text)) {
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
    this.publish(sourceKey, { segmentId, text, startMs: draft?.startMs ?? startMs, language }, endMs, true);
  }

  /** Persist drafts older than `persistTimeoutMs` as completed rows. */
  promoteTimedOutDrafts(nowMs: number): void {
    for (const [sourceKey, draft] of this.drafts) {
      const turn = this.turns.get(sourceKey)!;
      if (turn.persisted.has(draft.segmentId) || nowMs - draft.startMs < this.opts.persistTimeoutMs) continue;
      if (!this.publish(sourceKey, draft, Math.max(draft.startMs, turn.audioEndMs), true)) continue;
      turn.persisted.add(draft.segmentId);
      this.promoted++;
    }
  }

  /** A turn's word times arrived: look again for phrases its rows share with others. */
  refreshContests(sourceKey: string): void {
    for (const row of this.rows.values()) if (row.sourceKey === sourceKey) this.opts.contests.refreshRow(row, this.rows.values());
  }

  /** A transcription result for a turn: its words, on the meeting's clock. */
  noteAnswer(sourceKey: string, words: TimedWord[]): void {
    const answers = this.turns.get(sourceKey)?.answers;
    if (answers?.push(words)! > ANSWERS_KEPT) answers!.shift();
  }

  /** A source began or stopped around `tMs`: rows near it may now read differently. */
  sourceChanged(tMs: number): void { this.reconcile(tMs, tMs); }

  // ── names ─────────────────────────────────────────────────────────────────────────────────────

  /** A lane's label changed: re-send its rows under the same ids with the new speaker. */
  repaintSource(csrc: number, speaker: string): void {
    for (const row of this.rows.values()) if (row.csrc === csrc) this.rows.set(row.segmentId, { ...row, speaker });
    this.reconcile(-Infinity, Infinity);
  }

  /** Rows refused because their time did not fit their source, and not published since. */
  rejectedOwnership(): number { return this.refused.size; }

  /** Drafts persisted by the timeout. */
  timeoutPromotions(): number { return this.promoted; }

  // ── the one way out, in order ─────────────────────────────────────────────────────────────────

  /**
   * Publish one row, or refuse it.
   *
   * The end is clipped to the last audio the turn received. A completed row with text must fit
   * what its source owned (`ownershipMisfit`); a refused one is reported once, and an ordinary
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
      // An overdue draft is tried again on every frame.
      if (!this.refused.has(segmentId)) {
        this.refused.add(segmentId);
        opts.onRejectedOwnership?.(segment({ text, endMs: end, completed }), owned, misfit);
      }
      if (!turn.persisted.has(segmentId)) this.emit(segment({ text: '', endMs: startMs, completed: false }));
      return false;
    }
    if (completed) this.refused.delete(segmentId);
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
      this.heard.delete(segmentId);
      this.sent.delete(segmentId);
      this.opts.contests.removeRow(segmentId);
      this.opts.onSegment(last ? { ...last, text: '', completed: false } : segment);
      if (last?.completed) this.reconcile(last.startMs, last.endMs);
      return;
    }
    this.rows.set(segmentId, segment);
    if (!segment.completed) this.heard.delete(segmentId);
    else if (!isSameSpeech(this.heard.get(segmentId)?.row, segment)) {
      this.heard.set(segmentId, heardRow(segment, this.turns.get(segment.sourceKey)?.answers ?? [], this.opts.mix));
    }
    this.opts.contests.refreshRow(segment, this.rows.values());
    this.reconcile(segment.startMs, segment.endMs);
  }

  /** Send every row near [fromMs, toMs] that differs from what was last sent under its id. A
   *  completed row is sent without the words that another lane's row holds in its place; one with
   *  nothing of its own left is withdrawn, and comes back if that changes. */
  private reconcile(fromMs: number, toMs: number): void {
    const near = (row: TeamsCsrcTranscriptSegment): boolean =>
      row.startMs <= toMs + NEIGHBOUR_MS && row.endMs >= fromMs - NEIGHBOUR_MS;
    for (const whole of this.rows.values()) {
      if (!near(whole)) continue;
      const row = { ...whole, text: this.textOf(whole) };
      const last = this.sent.get(row.segmentId);
      if (!row.text) {
        this.sent.delete(row.segmentId);
        if (last) this.opts.onSegment({ ...last, text: '', completed: false });
        continue;
      }
      if (last && last.text === row.text && last.speaker === row.speaker && last.completed === row.completed
          && last.startMs === row.startMs && last.endMs === row.endMs && last.language === row.language) continue;
      this.sent.set(row.segmentId, row);
      this.opts.onSegment(row);
    }
  }

  /** What a row should read: a draft as it is, a completed row with only its own words. */
  private textOf(row: TeamsCsrcTranscriptSegment): string {
    const heard = this.heard.get(row.segmentId);
    if (!heard) return row.text;
    const others = [...this.heard.values()].filter(({ row: other }) => other.csrc !== row.csrc
      && other.startMs <= row.endMs + NEIGHBOUR_MS && other.endMs >= row.startMs - NEIGHBOUR_MS);
    return ownText(heard, others, this.opts.sounding);
  }
}

const isSameSpeech = (a: Pick<TeamsCsrcTranscriptSegment, 'text' | 'startMs' | 'endMs'> | undefined, b: TeamsCsrcTranscriptSegment): boolean =>
  a?.text === b.text && a.startMs === b.startMs && a.endMs === b.endMs;

/** True when `candidateText` starts with every word of `prefixText`, ignoring case and punctuation. */
function isWordPrefix(prefixText: string, candidateText: string): boolean {
  const words = (text: string): string[] => text.toLocaleLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [];
  const candidate = words(candidateText);
  return words(prefixText).every((word, i) => candidate[i] === word);
}
