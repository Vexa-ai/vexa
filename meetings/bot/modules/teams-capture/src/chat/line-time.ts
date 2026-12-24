/**
 * When a line was written, by what the page says to machines, and whether that was after the bot was let in.
 *
 * Teams' message ids are the server's time of writing in milliseconds; a `<time datetime>` holds the same instant.
 * The time a person sees is written in the page's language and zone and is never read.
 */
export interface LineTime {
  /** The earliest moment it can have been written (epoch ms). */
  ms: number;
  /** How much later it can have been: a time given to the minute says no more than the minute. */
  spreadMs: number;
}

const EARLIEST_MS = Date.UTC(2015, 0, 1);
const DAY_MS = 86_400_000;

/** The time in a message id, or null when the id is not a time. */
export function timeOfId(id: string): LineTime | null {
  if (!/^\d{13}$/.test(id)) return null;
  const ms = Number(id);
  return ms >= EARLIEST_MS && ms <= Date.now() + DAY_MS ? { ms, spreadMs: 0 } : null;
}

/** The time in a `datetime` attribute, or null when it names no zone: read here it would be another moment. */
export function timeOfDatetime(value: string): LineTime | null {
  const m = value.trim().match(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})$/i);
  const ms = m ? Date.parse(value.trim()) : NaN;
  if (!Number.isFinite(ms) || ms < EARLIEST_MS) return null;
  if (ms % 60_000 === 0) return { ms, spreadMs: 59_999 };
  return { ms, spreadMs: ms % 1000 === 0 ? 999 : 0 };
}

/** Null when nothing proves it. */
export function writtenWhen(time: LineTime | null, admittedAt: number): 'before' | 'after' | null {
  if (!time) return null;
  if (time.ms >= admittedAt) return 'after';
  return time.ms + time.spreadMs < admittedAt ? 'before' : null;
}
