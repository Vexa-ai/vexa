/**
 * A draft whose timeout publish is refused (its time does not fit what its source owned) is tried once in its turn,
 * not again on every frame: one refusal is counted and no empty row is sent over and over.
 *
 * Run: npx tsx src/teams-csrc/tests/refused-draft.test.ts
 */
import { ContestLedger } from '../contest-ledger.js';
import { OwnershipLog } from '../ownership.js';
import { TranscriptRows, type TeamsCsrcTranscriptSegment } from '../transcript-rows.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

const quiet = { sounding: () => [], mix: { loudest: () => 0.1, audibleMs: (startMs: number, endMs: number) => endMs - startMs } };
const reported: string[] = [];
const sent: TeamsCsrcTranscriptSegment[] = [];
const rows = new TranscriptRows({
  labelFor: () => 'Speaker A',
  ownership: new OwnershipLog(),   // the source owned nothing: every completed row is refused
  contests: new ContestLedger(),
  ...quiet,
  onSegment: (s) => sent.push(s),
  onRejectedOwnership: (s) => reported.push(s.segmentId),
  ownershipLookbackMs: 1200, ownershipSlackMs: 600, persistTimeoutMs: 4000,
});
rows.openTurn('csrc-9:1', 9, 0);
rows.noteAudio('csrc-9:1', 3000);
rows.draft('csrc-9:1', 'words of a draft', 0);
const drafts = sent.length;
// Ten seconds of frames, four a second, all past the timeout.
for (let t = 4000; t < 14_000; t += 250) rows.promoteTimedOutDrafts(t);
const after = sent.slice(drafts);
check('a refused draft is tried once in its turn', rows.rejectedOwnership() === 1, String(rows.rejectedOwnership()));
check('… and reported once', reported.length === 1, String(reported.length));
check('… and withdrawn once, not on every frame', after.filter((s) => !s.text).length <= 1, String(after.length));

// The confirmation of that turn is still judged, and a new turn starts with nothing refused.
rows.confirm('csrc-9:1', 'csrc-9:1:0', 'words of a draft', 0, 3000);
check('the confirmation is still judged', rows.rejectedOwnership() === 2, String(rows.rejectedOwnership()));
rows.releaseTurn('csrc-9:1');
rows.openTurn('csrc-9:2', 9, 16_000);
rows.noteAudio('csrc-9:2', 20_000);
rows.draft('csrc-9:2', 'next words', 16_000);
rows.promoteTimedOutDrafts(21_000);
check('a new turn\'s draft is tried again', rows.rejectedOwnership() === 3, String(rows.rejectedOwnership()));
check('every refusal is reported, once each', reported.length === 3, String(reported.length));

// A refused draft is tried again once what its source owned changes, and kept when it fits now.
{
  const ownership = new OwnershipLog();
  const kept: TeamsCsrcTranscriptSegment[] = [];
  const later = new TranscriptRows({
    labelFor: () => 'Speaker A', ownership, contests: new ContestLedger(), ...quiet, onSegment: (s) => kept.push(s),
    ownershipLookbackMs: 1200, ownershipSlackMs: 600, persistTimeoutMs: 4000,
  });
  later.openTurn('csrc-5:1', 5, 0);
  later.noteAudio('csrc-5:1', 3000);
  later.draft('csrc-5:1', 'late owner words', 0);
  later.promoteTimedOutDrafts(4000);
  ownership.record({ csrc: 5, active: true, tMs: 0 });
  ownership.record({ csrc: 5, active: false, tMs: 3000 });
  later.ownershipChanged(5);
  later.promoteTimedOutDrafts(4250);
  check('a refused draft that fits after its source\'s ownership changed is kept', kept.some((s) => s.completed && s.text === 'late owner words'),
    JSON.stringify(kept.map((s) => [s.text, s.completed])));
}

// A row the timeout persisted, refused once its turn's audio runs past what the source owned, is counted once, however
// many answers repeat its words.
{
  const ownership = new OwnershipLog();
  const said: string[] = [];
  const grown = new TranscriptRows({
    labelFor: () => 'Speaker A', ownership, contests: new ContestLedger(), ...quiet, onSegment: () => { /* */ },
    onRejectedOwnership: (s) => said.push(s.segmentId),
    ownershipLookbackMs: 1200, ownershipSlackMs: 600, persistTimeoutMs: 4000,
  });
  ownership.record({ csrc: 7, active: true, tMs: 0 });
  ownership.record({ csrc: 7, active: false, tMs: 3000 });
  grown.openTurn('csrc-7:1', 7, 0);
  grown.noteAudio('csrc-7:1', 3000);
  grown.draft('csrc-7:1', 'kept words', 0);
  grown.promoteTimedOutDrafts(4000);
  grown.noteAudio('csrc-7:1', 9000);
  for (let n = 0; n < 5; n++) grown.draft('csrc-7:1', 'kept words', 0);
  check('a persisted row refused as its turn grows is counted and reported once', grown.rejectedOwnership() === 1 && said.length === 1,
    `${grown.rejectedOwnership()} ${said.length}`);
}

if (failed) { console.error(`\n❌ refused-draft: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ refused-draft: a refused draft is tried once per turn');
process.exit(0);
