/**
 * Nextcloud Talk admission and removal verdicts over a stubbed page. No browser.
 *
 * Run: npx tsx src/nextcloudtalk/tests/admission.test.ts
 */

import { waitForNextcloudTalkMeetingAdmission } from '../admission';
import { talkRemovalReason } from '../removal';
import { AdmissionError } from '../../shared/admission';

let passed = 0;
let failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ''}`); failed++; }
}

/** The OCS fetch passes { method, url }; the leave-control probe passes an array; the join step
 *  passes { pressJoin }. */
function stubPage(room: () => { status: number; data?: any }, dom: { inCall: boolean; joinClicks: number }) {
  return {
    url: () => 'https://cloud.example.org/call/tok1',
    async waitForTimeout(_ms: number) {},
    async evaluate(_fn: any, arg?: any) {
      if (arg && 'method' in arg) return room();
      if (Array.isArray(arg)) return dom.inCall;
      if (arg && 'pressJoin' in arg) {
        if (!arg.pressJoin) return 'none';
        dom.joinClicks++; dom.inCall = true; return 'join';
      }
      return [];
    },
  } as any;
}

const botConfig = { platform: 'nextcloud_talk', botName: 'Note Taker' };

(async () => {
console.log('\n=== admission ===');
{
  const page = stubPage(() => ({ status: 404 }), { inCall: false, joinClicks: 0 });
  let err: any;
  try { await waitForNextcloudTalkMeetingAdmission(page, 60_000, botConfig); } catch (e) { err = e; }
  check('room 404 (not a member / gone) → join_failure', err instanceof AdmissionError && err.outcome === 'join_failure', String(err));
}
{
  const dom = { inCall: false, joinClicks: 0 };
  const page = stubPage(() => ({ status: 200, data: { hasCall: false } }), dom);
  let err: any;
  try { await waitForNextcloudTalkMeetingAdmission(page, 0, botConfig); } catch (e) { err = e; }
  check('no call running → never presses join, lobby_timeout', err instanceof AdmissionError && err.outcome === 'lobby_timeout' && dom.joinClicks === 0, `${err} clicks=${dom.joinClicks}`);
}
{
  const dom = { inCall: false, joinClicks: 0 };
  let n = 0;
  let clicksInLobby = -1;
  const page = stubPage(() => {
    if (++n < 6) return { status: 200, data: { hasCall: true, lobbyState: 1, participantType: 3 } };
    if (clicksInLobby < 0) clicksInLobby = dom.joinClicks;
    return { status: 200, data: { hasCall: true, lobbyState: 0, participantType: 3, participantFlags: dom.inCall ? 1 : 0 } };
  }, dom);
  const ok = await waitForNextcloudTalkMeetingAdmission(page, 60_000, botConfig);
  check('lobby → waits without pressing join, joins once it opens', ok === true && clicksInLobby === 0 && dom.joinClicks === 1, `inLobby=${clicksInLobby} total=${dom.joinClicks}`);
}

console.log('\n=== removal verdicts ===');
check('in call → none', talkRemovalReason({ status: 200, hasCall: true, participantFlags: 7 }) === null);
check('call ended → removal', /call ended/.test(talkRemovalReason({ status: 200, hasCall: false, participantFlags: 0 }) || ''));
check('kicked from call → removal', /no longer in the call/.test(talkRemovalReason({ status: 200, hasCall: true, participantFlags: 0 }) || ''));
check('removed from room / room deleted → removal', /room gone/.test(talkRemovalReason({ status: 404 }) || ''));
check('server hiccup (502) → keep polling', talkRemovalReason({ status: 502 }) === null);

console.log(`\n${passed} passed, ${failed} failed`);
if (failed) process.exit(1);
})();
