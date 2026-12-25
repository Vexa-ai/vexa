/**
 * The evidence the contest detector needs, kept bounded, and the count of phrases currently
 * contested between two lanes.
 *
 * Telemetry only: it changes no row. Which lane keeps a phrase is decided in `doubled-words.ts`.
 */
import {
  detectTeamsWordContest,
  type TeamsContestRow, type TeamsContestSubmission, type TeamsRoutedSpan, type TeamsWordContest,
} from './contested-words.js';

/** Routed spans and word times older than this behind the newest audio are dropped. */
const CONTEST_EVIDENCE_RETENTION_MS = 120_000;
/** Two routed frames closer than this are one span. */
const ROUTED_SPAN_JOIN_MS = 20;

export class ContestLedger {
  private spans: TeamsRoutedSpan[] = [];
  /** The span each source's next frame may extend. */
  private readonly lastSpan = new Map<number, TeamsRoutedSpan>();
  private submissions: TeamsContestSubmission[] = [];
  /** The pair of rows → the phrase they share. */
  private readonly open = new Map<string, TeamsWordContest>();

  /** Audio was routed to a source's lane over [startMs, endMs]. Also prunes old evidence. */
  recordRoutedSpan(csrc: number, startMs: number, endMs: number): void {
    const last = this.lastSpan.get(csrc);
    if (last && startMs <= last.endMs + ROUTED_SPAN_JOIN_MS) {
      last.endMs = Math.max(last.endMs, endMs);
    } else {
      const span = { csrc, startMs, endMs };
      this.spans.push(span);
      this.lastSpan.set(csrc, span);
    }
    const floorMs = endMs - CONTEST_EVIDENCE_RETENTION_MS;
    this.spans = this.spans.filter((span) => span.endMs >= floorMs);
    this.submissions = this.submissions.filter(({ observedAtMs }) => observedAtMs === undefined || observedAtMs >= floorMs);
  }

  /** Turns an offset in the audio a lane was given from `startMs` on into the time it was heard. The
   *  lane's audio has no gaps; the time between two routed spans does not count. */
  clock(csrc: number, startMs: number): (offsetMs: number) => number {
    const spans = this.spans.filter((span) => span.csrc === csrc && span.endMs > startMs)
      .map((span) => ({ startMs: Math.max(startMs, span.startMs), endMs: span.endMs }));
    return (offsetMs) => {
      let left = offsetMs;
      for (const span of spans) {
        if (left <= span.endMs - span.startMs) return span.startMs + left;
        left -= span.endMs - span.startMs;
      }
      return (spans.at(-1)?.endMs ?? startMs) + left;
    };
  }

  /** A transcription result for a turn, kept for its word times. */
  recordSubmission(submission: TeamsContestSubmission): void { this.submissions.push(submission); }

  /** A row was published or changed: test it against every other completed row. */
  refreshRow(row: TeamsContestRow, others: Iterable<TeamsContestRow>): void {
    const comparable = (r: TeamsContestRow): boolean => r.completed && r.text.trim() !== '';
    this.removeRow(row.segmentId);
    if (!comparable(row)) return;
    for (const other of others) {
      if (other.segmentId === row.segmentId || !comparable(other)) continue;
      const contest = detectTeamsWordContest(row, other, this.submissions, this.spans);
      if (contest) this.open.set([row.segmentId, other.segmentId].sort().join('~'), contest);
    }
  }

  /** A row was withdrawn: drop the contests it was part of. */
  removeRow(segmentId: string): void {
    for (const [pair, contest] of this.open) {
      if (contest.leftSegmentId === segmentId || contest.rightSegmentId === segmentId) this.open.delete(pair);
    }
  }

  /** How many pairs of rows currently share a contested phrase. */
  contestedPairs(): number { return this.open.size; }
}
