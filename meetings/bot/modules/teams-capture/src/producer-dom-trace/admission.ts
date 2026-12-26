/**
 * The checks one record passes before it is admitted.
 *
 * Every check ends in a typed refusal that names the rule and the line. Nothing is repaired or
 * skipped: a tape is admitted whole or not at all.
 */
import {
  TEAMS_PRODUCER_DOM_TRACE_SCHEMA, type TeamsProducerDomTraceHeader,
  type TeamsProducerDomTraceTileState, type TeamsProducerDomTraceAdmissionCode,
  TeamsProducerDomTraceAdmissionError, NAME_TOKENS, TILE_ID, MAX_RELATIVE_AT_MS,
} from './schema.js';

/** The header's keys, in the order they are written. */
const HEADER_KEYS = ['record', 'schema', 'platform', 'signal', 'provenance', 'timebase'] as const;
/** A tile-state row's keys, in the order they are written. */
const TILE_STATE_KEYS = ['record', 'atMs', 'tileId', 'nameToken', 'signalState', 'voiceState'] as const;

/** Keys that would carry page content or identity. Matched lowercased; refused as `raw-field`. */
const FORBIDDEN_DOM_KEYS = new Set([
  'participantid',
  'textcontent',
  'innerhtml',
  'aria-label',
  'arialabel',
  'title',
  'url',
  'class',
  'classname',
  'classlist',
  'classes',
]);

export function fail(code: TeamsProducerDomTraceAdmissionCode, line: number, message: string): never {
  throw new TeamsProducerDomTraceAdmissionError(code, line, message);
}

/** A parsed line must be a plain object. */
export function asRecord(value: unknown, line: number): Record<string, unknown> {
  if (value === null || Array.isArray(value) || typeof value !== 'object') {
    fail('invalid-record', line, 'record must be a JSON object');
  }
  return value as Record<string, unknown>;
}

/** Refuse a forbidden key as `raw-field`, any other extra key as `unknown-field`, and a missing key. */
function assertKeys(
  value: Record<string, unknown>,
  allowed: readonly string[],
  line: number,
): void {
  const allowedSet = new Set(allowed);
  for (const key of Object.keys(value)) {
    const normalized = key.toLowerCase();
    if (FORBIDDEN_DOM_KEYS.has(normalized)) {
      fail('raw-field', line, 'raw DOM fields are forbidden');
    }
    if (!allowedSet.has(key)) {
      fail('unknown-field', line, 'record contains an unknown field');
    }
  }
  for (const key of allowed) {
    if (!Object.prototype.hasOwnProperty.call(value, key)) {
      fail('invalid-record', line, `missing key "${key}"`);
    }
  }
}

/** The first record: exactly the header keys, each with the one value the schema allows. */
export function assertHeader(
  value: Record<string, unknown>,
  line: number,
): TeamsProducerDomTraceHeader {
  assertKeys(value, HEADER_KEYS, line);
  if (value.record !== 'header') {
    fail('invalid-header', line, 'first record must be "header"');
  }
  if (value.schema !== TEAMS_PRODUCER_DOM_TRACE_SCHEMA) {
    fail(
      'invalid-header',
      line,
      `schema must be "${TEAMS_PRODUCER_DOM_TRACE_SCHEMA}"`,
    );
  }
  if (value.platform !== 'teams') {
    fail('invalid-header', line, 'platform must be "teams"');
  }
  if (value.signal !== 'dom-outline') {
    fail('invalid-header', line, 'signal must be "dom-outline"');
  }
  if (value.provenance !== 'authored' && value.provenance !== 'captured') {
    fail('invalid-header', line, 'provenance must be "authored" or "captured"');
  }
  if (value.timebase !== 'relative-ms') {
    fail('invalid-header', line, 'timebase must be "relative-ms"');
  }
  return value as unknown as TeamsProducerDomTraceHeader;
}

/** A row: exactly the row keys, enums from their lists, an ordinal tile id, a relative whole atMs. */
export function assertTileState(
  value: Record<string, unknown>,
  line: number,
): TeamsProducerDomTraceTileState {
  assertKeys(value, TILE_STATE_KEYS, line);
  if (value.record !== 'tile-state') {
    fail('invalid-record', line, 'record must be "tile-state"');
  }
  if (
    typeof value.atMs !== 'number'
    || !Number.isSafeInteger(value.atMs)
    || value.atMs < 0
    || value.atMs > MAX_RELATIVE_AT_MS
  ) {
    fail(
      'time-not-relative',
      line,
      `atMs must be a relative integer from 0 to ${MAX_RELATIVE_AT_MS}`,
    );
  }
  if (typeof value.tileId !== 'string' || !TILE_ID.test(value.tileId)) {
    fail('invalid-tile-id', line, 'tileId must be a three-digit ordinal');
  }
  if (typeof value.nameToken !== 'string' || !NAME_TOKENS.has(value.nameToken)) {
    fail('invalid-enum', line, 'nameToken must be a fixed pseudonym token');
  }
  if (value.signalState !== 'present' && value.signalState !== 'absent') {
    fail('invalid-enum', line, 'signalState must be "present" or "absent"');
  }
  if (value.voiceState !== 'speaking' && value.voiceState !== 'silent') {
    fail('invalid-enum', line, 'voiceState must be "speaking" or "silent"');
  }
  return value as unknown as TeamsProducerDomTraceTileState;
}
