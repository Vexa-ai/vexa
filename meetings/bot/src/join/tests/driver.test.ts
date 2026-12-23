/**
 * join-driver seam (G1) — a TYPED `AdmissionError` outcome must map to the right `JoinOutcome`, so a
 * host DENIAL is recorded as a PERMANENT `rejected` (→ `awaiting_admission_rejected`), not collapsed
 * into a TRANSIENT, RETRIED `join_failure`. Regression for the wasted-respawn-on-denial bug: before the
 * fix the admission wait's throw fell through to the orchestrator's blanket `join_failure` catch, and
 * `lifecycle/retry.py` re-spawned a bot that was actually denied.
 *
 * Run: tsx src/join/tests/driver.test.ts
 */
import { AdmissionError, AuthSessionError, TeamsJoinRedirectError, TEAMS_AUTH_REDIRECT } from '@vexa/join';
import { acceptsRecordingNotice, admissionOutcomeToJoinOutcome, joinPlatform, joinStateReason, wantsIncomingVideoOff } from '../driver.js';
import type { JoinOutcome } from '../../orchestrator/ports.js';

let passed = 0, failed = 0;
const check = (name: string, cond: boolean) => {
  if (cond) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}`); failed++; }
};

// JoinOutcomes the orchestrator (OUTCOME_FAIL) + retry.py treat as PERMANENT (no retry):
// 'rejected' → awaiting_admission_rejected. Transient (retried): 'timeout' → awaiting_admission_timeout,
// 'error'/'blocked' → join_failure.
const PERMANENT_OUTCOMES = new Set<JoinOutcome>(['rejected', 'auth_missing']);

console.log('\n=== join-driver: AdmissionError outcome → JoinOutcome (G1) ===');

// The escalation's WHY rides the join layer's state detail (`callNeedsHumanHelpCallback(cfg, reason)`
// → onState('needs_human_help', { reason, screenshotPath })) — it must survive into the report.
check('state reason: needs_human_help detail → consent_required',
  joinStateReason({ reason: 'consent_required', screenshotPath: undefined }) === 'consent_required');
check('state reason: absent / blank / non-string → undefined',
  joinStateReason(undefined) === undefined && joinStateReason({ reason: '  ' }) === undefined && joinStateReason({ reason: 42 }) === undefined);

check('denial → rejected (permanent, not retried)', admissionOutcomeToJoinOutcome('denial') === 'rejected');
check('lobby_timeout → timeout (transient retry)', admissionOutcomeToJoinOutcome('lobby_timeout') === 'timeout');
check('join_failure → error', admissionOutcomeToJoinOutcome('join_failure') === 'error');
check('telemost is routed to its own join adapter', joinPlatform('telemost') === 'telemost');
check('unknown platform still falls back to google_meet', joinPlatform('unknown') === 'google_meet');

// The bug, end to end at the boundary: a real AdmissionError('denial') must NOT surface transient.
const denial = new AdmissionError('denial', 'Bot admission was rejected by meeting admin');
const mapped = admissionOutcomeToJoinOutcome(denial.outcome);
check('AdmissionError("denial").outcome maps to rejected', mapped === 'rejected');
check('a denial is PERMANENT (not a retried join_failure)', PERMANENT_OUTCOMES.has(mapped));
check('a denial does NOT map to the transient/retried classes', mapped !== 'error' && mapped !== 'timeout');

// A signed-out profile in authenticated mode: AuthSessionError IS an AdmissionError (the driver's
// single `instanceof` catch maps it — no re-raise → no blanket transient join_failure), and its
// typed outcome maps to the PERMANENT `auth_missing` (→ auth_session_missing, never re-spawned).
check('auth_session_missing → auth_missing', admissionOutcomeToJoinOutcome('auth_session_missing') === 'auth_missing');
const authErr = new AuthSessionError('Browser profile signed out — cannot authenticate with Google.');
check('AuthSessionError instanceof AdmissionError (driver catches, does not re-raise)', authErr instanceof AdmissionError);
const authMapped = admissionOutcomeToJoinOutcome(authErr.outcome);
check('AuthSessionError.outcome maps to auth_missing', authMapped === 'auth_missing');
check('a missing auth session is PERMANENT (not a retried join_failure)', PERMANENT_OUTCOMES.has(authMapped));
check('auth failure does NOT map to the transient/retried classes', authMapped !== 'error' && authMapped !== 'timeout');

// The platform says no meeting exists behind the link: another bot on the same link cannot do better.
check('meeting_not_found → not_found', admissionOutcomeToJoinOutcome('meeting_not_found') === 'not_found');

// The Teams sign-in-redirect terminal (#915) takes the OTHER branch on purpose: it is NOT an
// AdmissionError, so the driver re-raises it and the orchestrator's join catch stamps
// `reason: String(e)` onto the terminal event — the sealed CompletionReason enum has no value for
// "the anonymous join was handed to OAuth", so the discriminator has to ride the reason text.
// Mapping it to a JoinOutcome would drop the message at this seam (that branch emits no reason).
const teamsRedirect = new TeamsJoinRedirectError(
  TEAMS_AUTH_REDIRECT, 'https://login.microsoftonline.com/common/oauth2/v2.0/authorize', 'redirected',
);
check('TeamsJoinRedirectError is NOT an AdmissionError (driver re-raises → message survives)',
  !(teamsRedirect instanceof AdmissionError));
check('TeamsJoinRedirectError carries the typed reasonCode in its message',
  teamsRedirect.message.startsWith(`${TEAMS_AUTH_REDIRECT}:`));

console.log('\n=== join-driver: incoming video off after admission (Zoom only) ===');
check('zoom, no flag → turn incoming video off', wantsIncomingVideoOff({ platform: 'zoom' }) === true);
check('zoom, videoReceiveEnabled false → off', wantsIncomingVideoOff({ platform: 'zoom', videoReceiveEnabled: false }) === true);
check('zoom, videoReceiveEnabled true → keep video', wantsIncomingVideoOff({ platform: 'zoom', videoReceiveEnabled: true }) === false);
check('google_meet → untouched', wantsIncomingVideoOff({ platform: 'google_meet' }) === false);
check('teams → untouched', wantsIncomingVideoOff({ platform: 'teams' }) === false);
check('jitsi → untouched', wantsIncomingVideoOff({ platform: 'jitsi' }) === false);

console.log('\n=== join-driver: accepting Meet\'s recording notice is the operator\'s choice ===');
check('unset → not accepted', acceptsRecordingNotice({}) === false);
check('empty, 0, false or a typo → not accepted',
  ['', '0', 'false', 'yes please'].every((v) => !acceptsRecordingNotice({ VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE: v })));
check('1 or true → accepted', ['1', 'true', ' TRUE '].every((v) => acceptsRecordingNotice({ VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE: v })));

console.log(`\n${passed} passed, ${failed} failed`);
if (failed > 0) process.exit(1);
