/**
 * A meeting event as JSON text and back.
 */
import type { MeetingEvent } from './capture-v1.js';

export function encodeEvent(ev: MeetingEvent): string { return JSON.stringify(ev); }

/** Read one event, or null when the text is not JSON or lacks a string `kind` and a numeric `ts`. */
export function decodeEvent(json: string): MeetingEvent | null {
  try {
    const e = JSON.parse(json);
    if (typeof e?.kind !== 'string' || typeof e?.ts !== 'number') return null;
    return e as MeetingEvent;
  } catch { return null; }
}
