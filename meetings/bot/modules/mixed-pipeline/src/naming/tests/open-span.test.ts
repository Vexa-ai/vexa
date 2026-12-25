/**
 * A track that is still audible is credited for the time it has been heard: its span is open, not empty, while the
 * sweep passes over it.
 *
 * Run: npx tsx src/naming/tests/open-span.test.ts
 */
import { CoincidenceLedger } from '../coincidence.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

// One source audible from 10 s and never reported quiet; one name lit from 10 s to 20 s, its tile then dark.
const ledger = new CoincidenceLedger({ onEvidence: () => {} });
ledger.setTrackActive('7', true, 10_000);
for (let t = 11_000; t <= 21_000; t += 500) { ledger.paintHint('Alice', t, false); ledger.tick(t); }
ledger.paintHint('Alice', 21_000, true);
for (let t = 21_500; t <= 40_000; t += 500) ledger.tick(t);

const alice = ledger.evidenceFor('7')?.get('Alice');
check('the time a still-audible source and one lit name shared is credited to it', (alice?.supportMs ?? 0) >= 9000, JSON.stringify(alice));
check('… as one episode', alice?.episodes === 1, JSON.stringify(alice));

// The same source goes quiet at 25 s: the span closes there, and nothing after it is credited.
ledger.setTrackActive('7', false, 25_000);
ledger.paintHint('Bob', 41_000, false);
for (let t = 41_500; t <= 50_000; t += 500) { ledger.paintHint('Bob', t, false); ledger.tick(t); }
check('a source reported quiet is not credited afterwards', !ledger.evidenceFor('7')?.get('Bob'), JSON.stringify(ledger.evidenceFor('7')?.get('Bob')));

// A source whose off event never comes holds no one else's evidence back past a minute.
{
  const stuck = new CoincidenceLedger({ onEvidence: () => {} });
  stuck.setTrackActive('1', true, 0);                       // never reported quiet
  stuck.setTrackActive('2', true, 100_000);
  for (let t = 100_500; t <= 110_000; t += 500) { stuck.paintHint('Bob', t, false); stuck.tick(t); }
  stuck.setTrackActive('2', false, 110_000);
  stuck.paintHint('Bob', 110_000, true);
  for (let t = 110_500; t <= 130_000; t += 500) stuck.tick(t);
  const bob = stuck.evidenceFor('2')?.get('Bob');
  check('a source never reported quiet does not block another source\'s name after a minute', (bob?.supportMs ?? 0) >= 5000, JSON.stringify(bob));
}

if (failed) { console.error(`\n❌ naming open-span: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ naming open-span: an open span covers the time after its start');
process.exit(0);
