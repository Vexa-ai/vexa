/** The authored tape, and a writer of small tapes a test then spoils. */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const FIXTURE_PATH = fileURLToPath(
  new URL('../fixtures/producer-dom-trace.teams.authored.jsonl', import.meta.url),
);
export const FIXTURE_TEXT = readFileSync(FIXTURE_PATH, 'utf8');

/** One valid tile-state row, with fields replaced or added. */
export function row(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    record: 'tile-state',
    atMs: 0,
    tileId: 'tile-001',
    nameToken: 'SPEAKER_A',
    signalState: 'present',
    voiceState: 'speaking',
    ...overrides,
  };
}

/** A tape of these rows under a valid header. */
export function jsonl(...records: Array<Record<string, unknown>>): string {
  const header = {
    record: 'header',
    schema: 'producer_dom_trace.v1',
    platform: 'teams',
    signal: 'dom-outline',
    provenance: 'authored',
    timebase: 'relative-ms',
  };
  return `${[header, ...records].map((record) => JSON.stringify(record)).join('\n')}\n`;
}
