/**
 * Parse a tape, write a tape; writing re-parses what it wrote.
 */
import { fail, asRecord, assertHeader, assertTileState } from './admission.js';
import {
  TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS, TEAMS_PRODUCER_DOM_TRACE_MAX_TILES,
  type TeamsProducerDomTraceHeader, type TeamsProducerDomTraceTileState,
  type TeamsProducerDomTrace, TeamsProducerDomTraceAdmissionError,
} from './schema.js';

/** The header as JSON with keys in HEADER_KEYS order. */
function canonicalHeader(header: TeamsProducerDomTraceHeader): string {
  return JSON.stringify({
    record: header.record,
    schema: header.schema,
    platform: header.platform,
    signal: header.signal,
    provenance: header.provenance,
    timebase: header.timebase,
  });
}

/** A row as JSON with keys in TILE_STATE_KEYS order. */
function canonicalTileState(event: TeamsProducerDomTraceTileState): string {
  return JSON.stringify({
    record: event.record,
    atMs: event.atMs,
    tileId: event.tileId,
    nameToken: event.nameToken,
    signalState: event.signalState,
    voiceState: event.voiceState,
  });
}

/**
 * Read a tape from its text, or throw TeamsProducerDomTraceAdmissionError.
 *
 * In order: the line count is bounded before anything is parsed; no blank line; each line is a
 * JSON object; the first is the header; each row passes its checks; times never go back; the
 * number of distinct tiles is bounded.
 */
export function parseTeamsProducerDomTrace(jsonl: string): TeamsProducerDomTrace {
  if (jsonl.startsWith('\uFEFF')) {
    fail('invalid-record', 1, 'byte-order marks are not allowed');
  }
  const lines = jsonl.endsWith('\n')
    ? jsonl.slice(0, -1).split('\n')
    : jsonl.split('\n');
  if (lines.length < 2) {
    fail('invalid-record', 1, 'header and at least one tile-state are required');
  }
  if (lines.length > TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS) {
    fail(
      'record-limit',
      TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS + 1,
      `record count exceeds ${TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS}`,
    );
  }
  const blankLine = lines.findIndex((line) => line.trim() === '');
  if (blankLine >= 0) {
    fail('invalid-record', blankLine + 1, 'blank JSONL records are not allowed');
  }

  const records = lines.map((line, index) => {
    try {
      return asRecord(JSON.parse(line) as unknown, index + 1);
    } catch (error) {
      if (error instanceof TeamsProducerDomTraceAdmissionError) throw error;
      fail(
        'invalid-json',
        index + 1,
        'record is not valid JSON',
      );
    }
  });
  const header = assertHeader(records[0]!, 1);
  if (lines[0] !== canonicalHeader(header)) {
    fail(
      'invalid-record',
      1,
      'record is not canonical JSON; duplicate keys and alternate encodings are forbidden',
    );
  }
  const events: TeamsProducerDomTraceTileState[] = [];
  const tileIds = new Set<string>();
  let priorAtMs = -1;
  for (let index = 1; index < records.length; index++) {
    const event = assertTileState(records[index]!, index + 1);
    if (lines[index] !== canonicalTileState(event)) {
      fail(
        'invalid-record',
        index + 1,
        'record is not canonical JSON; duplicate keys and alternate encodings are forbidden',
      );
    }
    if (event.atMs < priorAtMs) {
      fail(
        'time-nonmonotonic',
        index + 1,
        `atMs ${event.atMs} is earlier than prior atMs ${priorAtMs}`,
      );
    }
    priorAtMs = event.atMs;
    if (!tileIds.has(event.tileId)) {
      if (tileIds.size >= TEAMS_PRODUCER_DOM_TRACE_MAX_TILES) {
        fail(
          'tile-limit',
          index + 1,
          `unique tile count exceeds ${TEAMS_PRODUCER_DOM_TRACE_MAX_TILES}`,
        );
      }
      const expectedTileId = `tile-${String(tileIds.size + 1).padStart(3, '0')}`;
      if (event.tileId !== expectedTileId) {
        fail(
          'invalid-tile-id',
          index + 1,
          `first-seen tileId must be the next ordinal ${expectedTileId}`,
        );
      }
      tileIds.add(event.tileId);
    }
    events.push(event);
  }
  return { header, events };
}

/**
 * Write a tape with its keys in the fixed order, one record per line, ending in a newline.
 * Two tapes with the same content are the same bytes. The result is parsed again before it is
 * returned, so this cannot produce a tape the parser would refuse.
 */
export function serializeTeamsProducerDomTrace(trace: TeamsProducerDomTrace): string {
  const lines = [
    canonicalHeader(trace.header),
    ...trace.events.map(canonicalTileState),
  ];
  const canonical = `${lines.join('\n')}\n`;
  // This is a public seam: type-shaped runtime input must not produce bytes the
  // corresponding admission parser would reject.
  parseTeamsProducerDomTrace(canonical);
  return canonical;
}
