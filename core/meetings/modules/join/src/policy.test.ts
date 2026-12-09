/**
 * join_policy (policy.ts): one object holds every retry, wait and timeout; a bad field keeps its default.
 *
 * Run: npx tsx src/policy.test.ts
 */
import { DEFAULT_JOIN_POLICY, normalizeJoinPolicy } from './policy';
import { setJoinPolicy, joinPolicy } from './_host';
import { readFileSync, existsSync } from 'fs';
import { join } from 'path';

let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}

const d = DEFAULT_JOIN_POLICY;
check('defaults = what the module ran before join_policy',
  d.google_meet.maxKnocks === 10 && d.google_meet.reknockBackoffMs.length === 0 && d.google_meet.reknockWipe === false &&
  d.google_meet.selectorPollMs === 300 && d.google_meet.ctaScanGraceMs === 8000 && d.google_meet.nameInputTimeoutMs === 120000 &&
  d.teams.avModalTries === 6 && d.zoom.permissionDialogTries === 3 && d.zoom.admissionCheckTries === 3 &&
  d.zoom.hostNotStartedMaxWaitMs === 600000 && d.jitsi.admissionCheckTries === 3, JSON.stringify(d));

{
  const { policy, problems } = normalizeJoinPolicy(undefined);
  check('absent → the defaults, no problems', JSON.stringify(policy) === JSON.stringify(d) && problems.length === 0);
}
{
  const { policy, problems } = normalizeJoinPolicy({ teams: { avModalTries: 9 }, zoom: { admissionCheckTries: 5 } });
  check('a subset merges over the defaults', policy.teams.avModalTries === 9 && policy.zoom.admissionCheckTries === 5 &&
    policy.google_meet.maxKnocks === 10 && problems.length === 0, JSON.stringify(problems));
}
{
  const { policy, problems } = normalizeJoinPolicy({ google_meet: { maxKnocks: 99, selectorPollMs: '300', bogus: 1 }, skype: {} });
  check('out of bounds / wrong type → that field keeps its default', policy.google_meet.maxKnocks === 10 && policy.google_meet.selectorPollMs === 300);
  check('… and every problem is named', problems.length === 4 && problems.some((p) => p.includes('maxKnocks=99')) &&
    problems.some((p) => p.includes('bogus')) && problems.some((p) => p.includes('skype')), JSON.stringify(problems));
}
{
  const { problems } = normalizeJoinPolicy('ten knocks');
  check('not an object → defaults + one problem', problems.length === 1);
}
{
  const before = JSON.stringify(DEFAULT_JOIN_POLICY);
  const { policy } = normalizeJoinPolicy({ google_meet: { reknockBackoffMs: [1000] } });
  policy.google_meet.reknockBackoffMs.push(5);
  check('the defaults are never mutated through a normalized copy', JSON.stringify(DEFAULT_JOIN_POLICY) === before);
}
{
  setJoinPolicy({ teams: { avModalTries: 2 } });
  check('setJoinPolicy installs the launch policy for joinPolicy()', joinPolicy().teams.avModalTries === 2);
  setJoinPolicy(undefined);
  check('setJoinPolicy(undefined) restores the defaults', joinPolicy().teams.avModalTries === 6);
}

{
  // meeting-api checks the same bounds from the contract's copy (invocation.v1/join-policy.bounds.json).
  const contract = join(__dirname, '..', '..', '..', 'contracts', 'invocation.v1', 'join-policy.bounds.json');
  if (existsSync(contract)) {
    check('bounds table is byte-equal to the invocation.v1 contract copy',
      readFileSync(contract, 'utf8') === readFileSync(join(__dirname, 'join-policy.bounds.json'), 'utf8'));
  }
}

console.log(`=== summary: ${passed} passed, ${failed} failed ===`);
if (failed) process.exit(1);
