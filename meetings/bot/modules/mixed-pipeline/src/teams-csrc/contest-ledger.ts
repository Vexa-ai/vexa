/**
 * The evidence the contest detector needs, kept bounded, and the count of phrases currently
 * contested between two lanes.
 *
 * Telemetry only. It changes no row and chooses no owner: both lanes may hold identical audio,
 * so anything that could pick one could pick the wrong speaker.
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
