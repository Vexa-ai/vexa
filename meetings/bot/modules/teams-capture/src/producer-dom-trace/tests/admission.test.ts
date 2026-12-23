/** Every reason a tape is refused, the exact limits, and the canonical round trip. */
import { parseTeamsProducerDomTrace, serializeTeamsProducerDomTrace } from '../codec.js';
import {
  TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS,
  TEAMS_PRODUCER_DOM_TRACE_MAX_TILES,
  TeamsProducerDomTraceAdmissionError,
  type TeamsProducerDomTraceAdmissionCode,
} from '../schema.js';
import { FIXTURE_TEXT, jsonl, row } from './tape.js';

function expectReject(
  label: string,
  input: string,
  expectedCode?: TeamsProducerDomTraceAdmissionCode,
): void {
  try {
    parseTeamsProducerDomTrace(input);
  } catch (error) {
    if (!(error instanceof TeamsProducerDomTraceAdmissionError)) {
      throw new Error(`validator rejected ${label} without a typed admission error`);
    }
    if (expectedCode !== undefined && error.code !== expectedCode) {
      throw new Error(
        `validator rejected ${label} with ${error.code}; expected ${expectedCode}`,
      );
    }
    if (input.includes('must-never-cross') && error.message.includes('must-never-cross')) {
      throw new Error(`validator echoed rejected private input for ${label}`);
    }
    console.log(`  ✅ rejects ${label} code=${error.code}`);
    return;
  }
  throw new Error(`validator admitted ${label}`);
}

const trace = parseTeamsProducerDomTrace(FIXTURE_TEXT);
if (trace.header.provenance !== 'authored') {
  throw new Error('fixture provenance must state authored honestly');
}
if (serializeTeamsProducerDomTrace(trace) !== FIXTURE_TEXT) {
  throw new Error('fixture is not canonical producer_dom_trace.v1 JSONL');
}
console.log(`TEAMS_TRACE_VALID records=${trace.events.length} provenance=${trace.header.provenance}`);
const capturedText = FIXTURE_TEXT.replace(
  '"provenance":"authored"',
  '"provenance":"captured"',
);
const capturedTrace = parseTeamsProducerDomTrace(capturedText);
if (
  capturedTrace.header.provenance !== 'captured'
  || serializeTeamsProducerDomTrace(capturedTrace) !== capturedText
) {
  throw new Error('captured provenance was rejected or relabeled during roundtrip');
}
try {
  serializeTeamsProducerDomTrace({ header: trace.header, events: [] });
  throw new Error('serializer admitted a header-only trace');
} catch (error) {
  if (!(error instanceof TeamsProducerDomTraceAdmissionError)) throw error;
}

expectReject('invalid JSON second record', `${jsonl().trimEnd()}\n{\n`, 'invalid-json');
expectReject('unknown keys', jsonl(row({ surprise: true })), 'unknown-field');
expectReject(
  'private unknown key without echo',
  jsonl(row({ 'must-never-cross': true })),
  'unknown-field',
);
for (const rawKey of [
  'participantId',
  'textContent',
  'innerHTML',
  'aria-label',
  'title',
  'URL',
]) {
  expectReject(
    `raw ${rawKey}`,
    jsonl(row({ [rawKey]: 'captured-value' })),
    'raw-field',
  );
}
expectReject(
  'raw class arrays',
  jsonl(row({ classes: ['vdi-frame-occlusion'] })),
  'raw-field',
);
expectReject('epoch atMs', jsonl(row({ atMs: 1_700_000_000_000 })), 'time-not-relative');
expectReject('nonmonotonic atMs', jsonl(row({ atMs: 20 }), row({
  atMs: 19,
  tileId: 'tile-002',
})), 'time-nonmonotonic');
expectReject(
  'unbounded tile IDs',
  jsonl(row({ tileId: 'tile-this-id-is-too-long' })),
  'invalid-tile-id',
);
expectReject(
  'name-like bounded tile IDs',
  jsonl(row({ tileId: 'tile-alice' })),
  'invalid-tile-id',
);
expectReject(
  'arbitrary name tokens',
  jsonl(row({ nameToken: 'CUSTOMER_NAME' })),
  'invalid-enum',
);
expectReject(
  'noncanonical platform',
  jsonl(row()).replace('"platform":"teams"', '"platform":"zoom"'),
  'invalid-header',
);
expectReject(
  'noncanonical provenance',
  jsonl(row()).replace('"provenance":"authored"', '"provenance":"synthetic"'),
  'invalid-header',
);
expectReject(
  'duplicate name token carrying private input',
  jsonl(row()).replace(
    '"nameToken":"SPEAKER_A"',
    '"nameToken":"must-never-cross","nameToken":"SPEAKER_A"',
  ),
  'invalid-record',
);
expectReject(
  'duplicate provenance',
  jsonl(row()).replace(
    '"provenance":"authored"',
    '"provenance":"captured","provenance":"authored"',
  ),
  'invalid-record',
);
const atRecordLimit = parseTeamsProducerDomTrace(jsonl(...Array.from(
  { length: TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS - 1 },
  (_, index) => row({ atMs: index }),
)));
const atTileLimit = parseTeamsProducerDomTrace(jsonl(...Array.from(
  { length: TEAMS_PRODUCER_DOM_TRACE_MAX_TILES },
  (_, index) => row({
    atMs: index,
    tileId: `tile-${String(index + 1).padStart(3, '0')}`,
  }),
)));
if (
  atRecordLimit.events.length !== TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS - 1
  || new Set(atTileLimit.events.map((event) => event.tileId)).size
    !== TEAMS_PRODUCER_DOM_TRACE_MAX_TILES
) {
  throw new Error('literal producer_dom_trace.v1 bounds rejected their exact maxima');
}
console.log(
  `TEAMS_TRACE_BOUNDS_GREEN records=${TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS} `
  + `tiles=${TEAMS_PRODUCER_DOM_TRACE_MAX_TILES}`,
);
expectReject(
  `more than ${TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS} records`,
  jsonl(...Array.from(
    { length: TEAMS_PRODUCER_DOM_TRACE_MAX_RECORDS },
    (_, index) => row({ atMs: index }),
  )),
  'record-limit',
);
expectReject(
  `more than ${TEAMS_PRODUCER_DOM_TRACE_MAX_TILES} unique tiles`,
  jsonl(...Array.from(
    { length: TEAMS_PRODUCER_DOM_TRACE_MAX_TILES + 1 },
    (_, index) => row({
      atMs: index,
      tileId: `tile-${String(index + 1).padStart(3, '0')}`,
    }),
  )),
  'tile-limit',
);
