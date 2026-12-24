/**
 * A row left out as another's copy comes back when the other row no longer holds it.
 */
import { ContestLedger } from '../contest-ledger.js';
import type { Stretch } from '../doubled-words.js';
import { OwnershipLog } from '../ownership.js';
import { TranscriptRows } from '../transcript-rows.js';

let failed = 0;
const check = (name: string, condition: boolean, detail: unknown = ''): void => {
  console.log(`  ${condition ? '✅' : '❌'} ${name}${condition ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!condition) failed++;
};

const shown = new Map<string, string>();
const ownership = new OwnershipLog();
for (const csrc of [1, 2]) ownership.record({ csrc, active: true, tMs: 0 });
const sounding: Record<number, Stretch[]> = { 1: [{ startMs: 0, endMs: 10_000 }], 2: [{ startMs: 10_000, endMs: 12_000 }] };
const rows = new TranscriptRows({
  labelFor: (csrc) => `Speaker ${csrc}`, ownership, contests: new ContestLedger(),
  sounding: (csrc) => sounding[csrc], mix: { loudest: () => 0.1, audibleMs: (startMs, endMs) => endMs - startMs },
  onSegment: ({ segmentId, text }) => { if (text) shown.set(segmentId, text); else shown.delete(segmentId); },
  ownershipLookbackMs: 600, ownershipSlackMs: 0, persistTimeoutMs: 4000,
});
const spoken = (text: string, startMs: number) =>
  text.split(' ').map((word, i) => ({ normalized: word, startMs: startMs + i * 1000, endMs: startMs + (i + 1) * 1000 }));

// One lane's draft of ten seconds is persisted; the end of it is on the other lane too.
rows.openTurn('csrc-1:1', 1, 0);
rows.noteAudio('csrc-1:1', 10_000);
rows.noteAnswer('csrc-1:1', spoken('we should also check the old water pipe this winter', 0));
rows.draft('csrc-1:1', 'we should also check the old water pipe this winter', 0);
rows.promoteTimedOutDrafts(10_000);
rows.openTurn('csrc-2:1', 2, 6000);
rows.noteAudio('csrc-2:1', 10_000);
rows.noteAnswer('csrc-2:1', spoken('water pipe this winter', 6000));
rows.confirm('csrc-2:1', 'csrc-2:1:6000', 'water pipe this winter', 6000, 10_000);
check('the end that both lanes have stands once', shown.size === 1 && !shown.has('csrc-2:1:6000'), [...shown]);

// The first lane then confirms only its first two seconds.
rows.confirm('csrc-1:1', 'csrc-1:1:0', 'we should', 0, 2000);
check('when that row is confirmed without it, the copy comes back at once',
  shown.get('csrc-1:1:0') === 'we should' && shown.get('csrc-2:1:6000') === 'water pipe this winter', [...shown]);

if (failed > 0) process.exit(1);
