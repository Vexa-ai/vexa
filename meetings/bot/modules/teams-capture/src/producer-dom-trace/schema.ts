/**
 * The tape format: a header, tile-state rows, limits, and the reasons a tape is refused.
 *
 * A tape is a recording of what the speaker watcher would see on the page, reduced to a closed
 * vocabulary: per tile, whether the voice outline is there and whether it is speaking, at a time
 * relative to the start. It holds no name, no participant id and no page text, so a tape made
 * from a real meeting can be kept as a test fixture. One line of JSON per record.
 */

export const TEAMS_PRODUCER_DOM_TRACE_SCHEMA = 'producer_dom_trace.v1' as const;

/** Header included. Checked before any line is parsed, so a huge file costs nothing. */
export const TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS = 4096;
export const TEAMS_PRODUCER_DOM_TRACE_MAX_TILES = 64;

/** The only values that may stand for a participant's name. */
export const teamsProducerDomTraceNameTokens = [
  'SPEAKER_A',
  'SPEAKER_B',
  'SPEAKER_C',
  'UNRESOLVED',
] as const;

export type TeamsProducerDomTraceNameToken =
  typeof teamsProducerDomTraceNameTokens[number];

export interface TeamsProducerDomTraceHeader {
  record: 'header';
  schema: typeof TEAMS_PRODUCER_DOM_TRACE_SCHEMA;
  platform: 'teams';
  signal: 'dom-outline';
  /** authored: written by hand for a test. captured: reduced from a real page before it left it. */
  provenance: 'authored' | 'captured';
  timebase: 'relative-ms';
}

/** Several tiles may be speaking at the same time; each row is one tile at one moment. */
export interface TeamsProducerDomTraceTileState {
  record: 'tile-state';
  atMs: number;
  tileId: string;
  nameToken: TeamsProducerDomTraceNameToken;
  signalState: 'present' | 'absent';
  voiceState: 'speaking' | 'silent';
}

export interface TeamsProducerDomTrace {
  header: TeamsProducerDomTraceHeader;
  events: TeamsProducerDomTraceTileState[];
}

/** Why a tape is refused. */
export type TeamsProducerDomTraceAdmissionCode =
  | 'invalid-json'        // a line is not JSON
  | 'invalid-record'      // a line is not an object, is blank, or the tape is empty
  | 'unknown-field'       // a key outside the format
  | 'raw-field'           // a key that names page content (see FORBIDDEN_DOM_KEYS)
  | 'invalid-header'      // the first record is not the header this schema defines
  | 'invalid-enum'        // a value outside its closed list
  | 'invalid-tile-id'     // a tile id that is not tile-NNN
  | 'record-limit'        // more than TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS lines
  | 'tile-limit'          // more than TEAMS_PRODUCER_DOM_TRACE_MAX_TILES distinct tiles
  | 'time-not-relative'   // atMs negative, fractional, or beyond MAX_RELATIVE_AT_MS
  | 'time-nonmonotonic';

/** A tape was refused: which rule, and on which line (1-based). */
export class TeamsProducerDomTraceAdmissionError extends Error {
  constructor(
    readonly code: TeamsProducerDomTraceAdmissionCode,
    readonly line: number,
    message: string,
  ) {
    super(
      `TEAMS_PRODUCER_DOM_TRACE_${code.toUpperCase().replace(/-/g, '_')} `
      + `line=${line}: ${message}`,
    );
    this.name = 'TeamsProducerDomTraceAdmissionError';
  }
}

export const NAME_TOKENS = new Set<string>(teamsProducerDomTraceNameTokens);

/** Tile ids are ordinals. A free string such as "tile-alice" would let a name in. */
export const TILE_ID = /^tile-[0-9]{3}$/;
/** A relative time is at most ten minutes; anything larger is a wall-clock time written by mistake. */
export const MAX_RELATIVE_AT_MS = 10 * 60 * 1000;
