/**
 * The Nextcloud Talk removal watch and the leave, over a stubbed page on the test clock. No browser.
 * The page is first given the call it joins, as joinNextcloudTalkMeeting does.
 *
 * Run: npx tsx src/nextcloudtalk/tests/removal.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { startNextcloudTalkRemovalMonitor } from '../removal';
import { leaveNextcloudTalkMeeting } from '../leave';
import * as api from '../api';

let passed = 0;
let failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ''}`); failed++; }
}

const CALL = 'https://cloud.example.org/call/tok1';
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** A page that is on the call until `leaveAt`, then on another page of the same server. The room
 *  answers 404 from then on, as it does for a bot removed from the room. `reads` lists the room
 *  addresses asked for. */
function stubPage(leaveAt: number) {
  const reads: string[] = [];
  const gone = () => Date.now() >= leaveAt;
  const page: any = {
    reads,
    url: () => (gone() ? 'https://cloud.example.org/apps/spreed/' : CALL),
    on: () => {}, off: () => {}, isClosed: () => false,
    mainFrame: () => page,
    async evaluate(_fn: any, arg?: any) {
      if (arg && 'method' in arg) {
        reads.push(`${arg.method} ${arg.url}`);
        return gone() ? { status: 404 } : { status: 200, data: { hasCall: true, participantFlags: 1 } };
      }
      return undefined;
    },
  };
  // What the join does with the call it was given (absent where the join keeps no call).
  (api as any).rememberTalkCall?.(page, api.parseTalkCallUrl(CALL));
  return page;
}

(async () => {
  console.log('\n=== removal watch ===');
  {
    const start = Date.now();
    const page = stubPage(start + 60_000);
    let removedAfter: number | null = null;
    const stop = startNextcloudTalkRemovalMonitor(page, () => { removedAfter ??= Date.now() - start; });
    while (removedAfter === null && Date.now() - start < 300_000) await sleep(1_000);
    stop();
    check('bot removed and the page moved off the call → removal is reported',
      removedAfter !== null && removedAfter < 120_000, `removedAfter=${removedAfter} reads=${page.reads.length}`);
    check('every room read names the joined call',
      page.reads.length > 0 && page.reads.every((u: string) => u.startsWith('GET ') && u.endsWith('/room/tok1')), JSON.stringify(page.reads.slice(-2)));
  }

  console.log('\n=== leave after the page moved off the call ===');
  {
    const page = stubPage(Date.now());
    await leaveNextcloudTalkMeeting(page, undefined, 'test');
    check('the API leave is sent for the joined call',
      page.reads.some((u: string) => u === 'DELETE https://cloud.example.org/ocs/v2.php/apps/spreed/api/v4/call/tok1'), JSON.stringify(page.reads));
  }

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})();
