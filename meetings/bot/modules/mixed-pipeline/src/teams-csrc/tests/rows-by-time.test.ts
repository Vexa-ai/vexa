/** The rows found around a moment are the ones a look through all of them would find. */
import { areNeighbours } from '../doubled-words.js';
import { RowsByTime } from '../rows-by-time.js';

let seed = 5;
const random = (below: number): number => Math.floor((seed = (seed * 48271) % 2147483647) / 2147483647 * below);
const rows = new RowsByTime<{ segmentId: string; startMs: number; endMs: number }>();
const all = new Map<string, { segmentId: string; startMs: number; endMs: number }>();
let wrong = 0;
for (let i = 0; i < 5000; i++) {
  const segmentId = String(random(300));
  if (random(4) === 0) {
    rows.delete(segmentId);
    all.delete(segmentId);
  } else {
    const startMs = random(600_000);
    const row = { segmentId, startMs, endMs: startMs + random(40_000) };
    rows.set(row);
    all.set(segmentId, row);
  }
  const from = random(600_000);
  const stretch = { startMs: from, endMs: from + random(30_000) };
  const ids = (found: Iterable<{ segmentId: string }>): string => [...found].map((row) => row.segmentId).sort().join();
  if (ids(rows.around(stretch)) !== ids([...all.values()].filter((row) => areNeighbours(row, stretch)))) wrong++;
}
console.log(`  ${wrong ? '❌' : '✅'} the rows around a moment are found among rows that come, move and go (${wrong} of 5000 differ)`);
if (wrong > 0) process.exit(1);
