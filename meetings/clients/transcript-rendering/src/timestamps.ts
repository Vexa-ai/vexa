/**
 * Parse a timestamp string as UTC.
 *
 * Many transcription APIs return timestamps without timezone suffix
 * (e.g., "2025-12-11T14:20:25.222296") which JavaScript interprets as local time.
 * This function ensures UTC interpretation by appending 'Z' when no timezone is present.
 * A zone is 'Z' or an offset written +HH:MM or +HHMM; the latter is read as +HH:MM.
 */
export function parseUTCTimestamp(timestamp: string): Date {
  const hasZone = /[zZ]$/.test(timestamp) || /[+-]\d{2}:?\d{2}$/.test(timestamp);
  if (!hasZone) return new Date(`${timestamp}Z`);
  // ECMAScript defines only the +HH:MM form; any other is left to each engine.
  return new Date(timestamp.replace(/([+-]\d{2})(\d{2})$/, '$1:$2'));
}

/** Parsed instants by timestamp text; cleared whole when it reaches its bound. */
const instants = new Map<string, number>();
const INSTANTS_MAX = 100_000;

/**
 * The instant in ms that a timestamp names, NaN when unreadable. Remembered per
 * text, since every tick sorts and compares the whole meeting again.
 */
export function instantOf(timestamp: string): number {
  let at = instants.get(timestamp);
  if (at === undefined) {
    if (instants.size >= INSTANTS_MAX) instants.clear();
    at = parseUTCTimestamp(timestamp).getTime();
    instants.set(timestamp, at);
  }
  return at;
}

/**
 * Order two absolute timestamps by the instant they name, not by their text, so
 * "…:25Z" comes before "…:25.5Z". Unreadable timestamps come after readable ones,
 * and text order decides between equal instants and between unreadable ones.
 */
export function compareTimestamps(a: string, b: string): number {
  const ta = instantOf(a);
  const tb = instantOf(b);
  const na = Number.isNaN(ta), nb = Number.isNaN(tb);
  if (na !== nb) return na ? 1 : -1;
  if (!na && ta !== tb) return ta - tb;
  return a.localeCompare(b);
}
