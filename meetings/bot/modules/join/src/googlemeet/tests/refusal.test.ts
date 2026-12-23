/**
 * The re-knock loop for Meet refusing a knock ("You can't join this video call", refusal.ts).
 *
 * Meet's refusal is flaky (join harness, 29 Oct 2026: 9 of 22 knocks refused; every refused bot
 * got through on its second or third knock), so a refused knock is retried up to
 * join_policy google_meet.maxKnocks (default 10) within the same lobby budget. Waits between knocks and
 * the fresh-guest wipe exist but are off unless the policy sets them. Anything else ends the loop untouched.
 *
 * Run: npx tsx src/googlemeet/tests/refusal.test.ts
 */
import {
  knockUntilGoogleAccepts, GoogleJoinRefusedError, GoogleKnockExpiredError, GOOGLE_GUEST_BLOCKED, GOOGLE_JOIN_REFUSED, googleKnockConfig,
  watchGoogleJoinRefusal, throwIfGoogleJoinRefused, noteLobbyCta, resetGoogleJoinRefusal, ctaKeyOf,
} from '../refusal';
import { setJoinPolicy } from '../../_host';
import { DEFAULT_JOIN_POLICY } from '../../policy';
import { AdmissionError } from '../../shared/admission';
import { waitForAnySelector, waitForLobbyCta } from '../lobby-wait';

let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}

const page: any = {};
const refused = () => new GoogleJoinRefusedError('CreateMeetingDevice answered HTTP 403');
// No real waiting in tests: the re-knock waits are injected.
const fast = { sleep: async () => {} };

(async () => {
  console.log('\n=== knockUntilGoogleAccepts ===');

  // Refused, refused, then the host's lobby admits: three knocks, admitted.
  {
    let knocks = 0;
    const got = await knockUntilGoogleAccepts(page, 900_000, async () => {
      knocks++;
      if (knocks < 3) throw refused();
      return true;
    }, Date.now, fast);
    check('refused twice, then admitted → admitted on knock 3', got === true && knocks === 3, `got=${got} knocks=${knocks}`);
  }

  // Refused every time: stops at the bound and says how many knocks Meet refused.
  {
    let knocks = 0;
    const err = await knockUntilGoogleAccepts(page, 900_000, async () => { knocks++; throw refused(); }, Date.now, fast).catch((e) => e);
    check(`refused every knock → stops after ${DEFAULT_JOIN_POLICY.google_meet.maxKnocks}`, knocks === DEFAULT_JOIN_POLICY.google_meet.maxKnocks, `knocks=${knocks}`);
    check('… typed denial', err instanceof GoogleJoinRefusedError && err.outcome === 'denial', String(err));
    check('… message names the refusal and the knock count',
      err?.message?.startsWith(`${GOOGLE_JOIN_REFUSED}: Google Meet refused the join on ${DEFAULT_JOIN_POLICY.google_meet.maxKnocks} of ${DEFAULT_JOIN_POLICY.google_meet.maxKnocks} knocks`) &&
      /never received a request/.test(err.message), err?.message);
  }

  // What Meet returned rides the refusal — the refusing call, its status and body, and the refusal
  // element's text only; and the last knock's answer survives the re-knock loop.
  {
    let onResponse: ((r: any) => void) | undefined;
    const fake: any = {
      on: (ev: string, cb: any) => { if (ev === 'response') onResponse = cb; },
      locator: () => ({ first: () => ({ isVisible: async () => true, innerText: async () => "You can't join this video call" }) }),
    };
    watchGoogleJoinRefusal(fake);
    onResponse!({ status: () => 403, url: () => 'https://meet.google.com/$rpc/google.rtc.meetings.v1.MeetingSpaceService/ResolveMeetingSpace',
                  text: async () => '[[7,"denied",["MEETING_SPACE_RESTRICTED"]]]' });
    const err = await throwIfGoogleJoinRefused(fake, 'test').catch((e) => e);
    const pr = err?.platformResponse;
    check('refusal carries the call, status, body and the refusal element text',
      pr?.call === 'ResolveMeetingSpace' && pr?.status === 403 && /MEETING_SPACE_RESTRICTED/.test(pr?.body ?? '') &&
      pr?.page_text === "You can't join this video call", JSON.stringify(pr));
    const last = await knockUntilGoogleAccepts(page, 900_000, async () => { throw err; }, Date.now, fast).catch((e) => e);
    check('… and the last knock\'s answer survives the re-knock loop', last?.platformResponse === pr, JSON.stringify(last?.platformResponse));
    const big = 'x'.repeat(5000);
    onResponse!({ status: () => 403, url: () => '/$rpc/x.MeetingDeviceService/CreateMeetingDevice', text: async () => big });
    const err2 = await throwIfGoogleJoinRefused(fake, 'test').catch((e) => e);
    check('… the body is capped in the browser', (err2?.platformResponse?.body ?? '').length === 2000, String(err2?.platformResponse?.body?.length));
  }

  // Where the refusal came relative to the lobby's button, and which button (an OPEN room can be
  // refused at ResolveMeetingSpace, before any button; a room that lets
  // guests knock offers «Ask to join» first).
  {
    let onResponse: ((r: any) => void) | undefined;
    const mk = (): any => ({
      on: (ev: string, cb: any) => { if (ev === 'response') onResponse = cb; },
      locator: () => ({ first: () => ({ isVisible: async () => false, innerText: async () => '' }) }),
    });
    const before = mk();
    watchGoogleJoinRefusal(before);
    onResponse!({ status: () => 403, url: () => '/$rpc/x.MeetingSpaceService/ResolveMeetingSpace', text: async () => '[7,"The caller does not have permission"]' });
    const e1 = await throwIfGoogleJoinRefused(before, 'test').catch((e) => e);
    check('1c: refused at lobby load → before_cta, no button, ResolveMeetingSpace',
      e1?.platformResponse?.refused_at === 'before_cta' && e1?.platformResponse?.cta === 'none' && e1?.platformResponse?.call === 'ResolveMeetingSpace',
      JSON.stringify(e1?.platformResponse));
    const after = mk();
    watchGoogleJoinRefusal(after);
    noteLobbyCta(after, '//button[.//span[text()="Ask to join"]]');
    onResponse!({ status: () => 403, url: () => '/$rpc/x.MeetingDeviceService/CreateMeetingDevice', text: async () => '[7]' });
    const e2 = await throwIfGoogleJoinRefused(after, 'test').catch((e) => e);
    check('1c: refused at the knock after «Ask to join» → after_cta, ask_to_join, CreateMeetingDevice',
      e2?.platformResponse?.refused_at === 'after_cta' && e2?.platformResponse?.cta === 'ask_to_join' && e2?.platformResponse?.call === 'CreateMeetingDevice',
      JSON.stringify(e2?.platformResponse));
    resetGoogleJoinRefusal(after);
    onResponse!({ status: () => 403, url: () => '/$rpc/x.MeetingSpaceService/ResolveMeetingSpace', text: async () => '[7]' });
    const e3 = await throwIfGoogleJoinRefused(after, 'test').catch((e) => e);
    check('1c: a new knock forgets the last knock\'s button', e3?.platformResponse?.refused_at === 'before_cta', JSON.stringify(e3?.platformResponse));
    check('1c: selector keys', ctaKeyOf('button:has-text("Join now")') === 'join_now' && ctaKeyOf('button:has-text("Join")') === 'join_now'
      && ctaKeyOf('button:has-text("Switch here")') === 'switch_here' && ctaKeyOf('button[jsname]:not([aria-label]):has(span)') === 'other');
  }

  // A host denial, a lobby timeout or a crash is not re-knocked.
  for (const [label, e] of [
    ['host denial', new AdmissionError('denial', 'Bot admission was rejected by meeting admin')],
    ['lobby timeout', new AdmissionError('lobby_timeout', 'still in the waiting room')],
    ['crash', new Error('Target page, context or browser has been closed')],
  ] as const) {
    let knocks = 0;
    const err = await knockUntilGoogleAccepts(page, 900_000, async () => { knocks++; throw e; }, Date.now, fast).catch((x) => x);
    check(`${label} → one knock, error passed through unchanged`, knocks === 1 && err === e, `knocks=${knocks}`);
  }

  // Re-knocks share the issued lobby budget (the waits count against it); a budget too short for the
  // next wait ends the loop.
  {
    let clock = 0;
    const budgets: number[] = [];
    const err = await knockUntilGoogleAccepts(page, 60_000, async (remaining) => {
      budgets.push(remaining);
      clock += 10_000;
      throw refused();
    }, () => clock, { backoffMs: [15_000, 30_000], sleep: async (ms) => { clock += ms; } }).catch((x) => x);
    // knock 1 at 0 (60 s left), +10 s, wait 15 s → knock 2 at 25 s (35 s left), +10 s; 25 s left < 30 s wait.
    check('re-knock gets the remaining budget, not a fresh one', budgets[0] === 60_000 && budgets[1] === 35_000, JSON.stringify(budgets));
    check('… and the loop stops when the budget cannot hold the next wait', budgets.length === 2 && err instanceof GoogleJoinRefusedError && /on 2 of 2 knocks/.test(err.message), `knocks=${budgets.length} ${err?.message}`);
  }

  // The schedule: 5 knocks, waiting 15, 30, 60, 120 s before knocks 2-5, all inside a 15-min lobby budget.
  {
    let clock = 0;
    const waits: number[] = [];
    const at: number[] = [];
    const err = await knockUntilGoogleAccepts(page, 900_000, async () => {
      at.push(clock);
      clock += 5_000;
      throw refused();
    }, () => clock, { maxKnocks: 5, backoffMs: [15_000, 30_000, 60_000, 120_000], sleep: async (ms) => { waits.push(ms); clock += ms; } }).catch((x) => x);
    check('configured: 5 knocks', at.length === 5, `knocks=${at.length}`);
    check('configured waits 15/30/60/120 s between them', JSON.stringify(waits) === JSON.stringify([15_000, 30_000, 60_000, 120_000]), JSON.stringify(waits));
    check('knock 5 starts 245 s after knock 1 (well inside 15 min)', at[4] === 245_000, JSON.stringify(at));
    check('… refusal names 5 of 5 knocks', err instanceof GoogleJoinRefusedError && err.message.startsWith(`${GOOGLE_JOIN_REFUSED}: Google Meet refused the join on 5 of 5 knocks`), err?.message);
  }

  // An anonymous bot re-knocks as a fresh guest: the state is wiped after each wait, before the next
  // knock, never after the last one; a signed-in bot keeps its profile (no wipe at all).
  for (const freshen of [true, false]) {
    const events: string[] = [];
    await knockUntilGoogleAccepts(page, 900_000, async () => { events.push('knock'); throw refused(); }, Date.now, {
      maxKnocks: 5, backoffMs: [1],
      freshen,
      sleep: async () => { events.push('wait'); },
      freshenState: async () => { events.push('fresh'); },
    }).catch(() => {});
    const want = freshen
      ? ['knock', 'wait', 'fresh', 'knock', 'wait', 'fresh', 'knock', 'wait', 'fresh', 'knock', 'wait', 'fresh', 'knock']
      : ['knock', 'wait', 'knock', 'wait', 'knock', 'wait', 'knock', 'wait', 'knock'];
    check(freshen ? 'anonymous bot: wait, wipe, knock; no wipe after the last' : 'signed-in bot: never wiped',
      JSON.stringify(events) === JSON.stringify(want), events.join(','));
  }

  // A refusal then admission waits once and never wipes again.
  {
    const events: string[] = [];
    let knocks = 0;
    const got = await knockUntilGoogleAccepts(page, 900_000, async () => {
      events.push('knock');
      if (++knocks === 1) throw refused();
      return true;
    }, Date.now, { freshen: true, backoffMs: [1], sleep: async () => { events.push('wait'); }, freshenState: async () => { events.push('fresh'); } });
    check('refused once, admitted on knock 2 → one wait, one wipe', got === true && events.join(',') === 'knock,wait,fresh,knock', events.join(','));
  }

  // Defaults: 10 knocks, no extra wait (today's ~11 s spacing), no wipe.
  {
    let knocks = 0;
    const slept: number[] = [];
    const err = await knockUntilGoogleAccepts(page, 900_000, async () => { knocks++; throw refused(); }, Date.now,
      { sleep: async (ms) => { slept.push(ms); } }).catch((e) => e);
    check('default: 10 knocks, never sleeps', DEFAULT_JOIN_POLICY.google_meet.maxKnocks === 10 && knocks === 10 && slept.length === 0, `knocks=${knocks} slept=${slept}`);
    check('… refusal names 10 of 10 knocks', err?.message?.startsWith(`${GOOGLE_JOIN_REFUSED}: Google Meet refused the join on 10 of 10 knocks`), err?.message);
    check('default backoff is empty', DEFAULT_JOIN_POLICY.google_meet.reknockBackoffMs.length === 0, JSON.stringify(DEFAULT_JOIN_POLICY.google_meet.reknockBackoffMs));
  }

  // The knock settings come from the launch's join_policy, and nothing else (no env).
  {
    setJoinPolicy(undefined);
    const d = googleKnockConfig();
    check('policy: none installed → 10 knocks, no waits, no wipe', d.maxKnocks === 10 && d.backoffMs.length === 0 && d.wipe === false, JSON.stringify(d));
    process.env.VEXA_GOOGLE_JOIN_MAX_KNOCKS = '3';
    check('policy: the env var is not read', googleKnockConfig().maxKnocks === 10);
    delete process.env.VEXA_GOOGLE_JOIN_MAX_KNOCKS;
    setJoinPolicy({ google_meet: { maxKnocks: 7, reknockBackoffMs: [5000, 10000], reknockWipe: true } });
    const c = googleKnockConfig();
    check('policy: valid values are used', c.maxKnocks === 7 && JSON.stringify(c.backoffMs) === '[5000,10000]' && c.wipe === true, JSON.stringify(c));
    let knocks = 0;
    await knockUntilGoogleAccepts(page, 900_000, async () => { knocks++; throw refused(); }, Date.now, fast).catch(() => {});
    check('policy: the loop knocks the policy\'s maxKnocks (7)', knocks === 7, `knocks=${knocks}`);
    for (const bad of [0, 21, 3.5, 'ten', -1]) {
      setJoinPolicy({ google_meet: { maxKnocks: bad } });
      check(`policy: maxKnocks ${JSON.stringify(bad)} → 10`, googleKnockConfig().maxKnocks === 10);
    }
    setJoinPolicy({ google_meet: { reknockBackoffMs: [120000] } });
    // 10 knocks × 120 s (last value repeats) = 9 waits × 120 s = 1080 s > 600 s total → refused.
    check('policy: waits totalling over 600 s → none', googleKnockConfig().backoffMs.length === 0);
    setJoinPolicy({ google_meet: { maxKnocks: 5, reknockBackoffMs: [120000] } });
    check('policy: the same waits fit with 5 knocks (480 s)', googleKnockConfig().backoffMs.length === 1);
    setJoinPolicy(undefined);
  }

  // Admitted on the first knock: no re-knock.
  {
    let knocks = 0;
    const got = await knockUntilGoogleAccepts(page, 60_000, async () => { knocks++; return true; }, Date.now, fast);
    check('admitted on knock 1 → one knock', got === true && knocks === 1, `knocks=${knocks}`);
  }

  // The lobby waits stop on a refusal instead of running out their 120 s / 60 s budget (the pre-click
  // refusal: ResolveMeetingSpace 403 while the bot still waits for the name field).
  {
    const blank: any = {
      locator: () => ({ first: () => ({ isVisible: async () => false }) }),
      waitForTimeout: async () => {},
      screenshot: async () => {},
    };
    let polls = 0;
    const guard = async () => { if (++polls >= 3) throw refused(); };
    const t = Date.now();
    const nameErr = await waitForAnySelector(blank, ['input[type="text"]'], 120_000, 'name input', guard).catch((e) => e);
    check('name-input wait ends on the refusal guard, typed', nameErr instanceof GoogleJoinRefusedError && polls === 3 && Date.now() - t < 5_000, `${nameErr?.name} polls=${polls}`);
    polls = 0;
    const ctaErr = await waitForLobbyCta(blank, ['button:has-text("Ask to join")'], 60_000, 'join button', guard).catch((e) => e);
    check('join-button wait ends on the refusal guard, typed', ctaErr instanceof GoogleJoinRefusedError && polls === 3, `${ctaErr?.name} polls=${polls}`);
  }

  console.log('\n=== Meet ended the request unanswered: ask again only when the policy allows it ===');
  {
    const run = async (budget: number, openMs: number[], max?: number, last: () => boolean = () => true) => {
      let clock = 0;
      const budgets: number[] = [];
      const got = await knockUntilGoogleAccepts(page, budget, async (remaining) => {
        budgets.push(remaining);
        const open = openMs[budgets.length - 1];
        if (open === undefined) return last();
        clock += open;
        throw new GoogleKnockExpiredError('Meet showed "No one responded to your request to join the call"');
      }, () => clock, { ...fast, ...(max ? { maxRequests: max } : {}) }).catch((e) => e);
      return { got, budgets };
    };
    const off = await run(900_000, [600_000]);
    check('default policy: Meet\'s expiry ends the join as before', off.budgets.length === 1 && off.got?.outcome === 'lobby_timeout'
      && /^Google Meet ended the join request, nobody admitted the bot: /.test(off.got.message), off.got?.message);
    const again = await run(900_000, [600_000], 3);
    check('maxRequests 3: asked again, admitted, within the budget left', again.got === true && again.budgets[1] === 300_000, JSON.stringify(again.budgets));
    const short = await run(650_000, [600_000], 3);
    check('under 60 s left → no new request', short.budgets.length === 1 && short.got instanceof GoogleKnockExpiredError);
    const quick = await run(900_000, [20_000], 3);
    check('ended after 20 s → no new request (no tight loop)', quick.budgets.length === 1);
    const many = await run(3_600_000, [600_000, 600_000, 600_000, 600_000], 3);
    check('every request expires → stops at maxRequests', many.budgets.length === 3 && many.got?.outcome === 'lobby_timeout');
    const denied = await run(900_000, [600_000], 3, () => { throw new AdmissionError('denial', 'host said no'); });
    check('a host denial of the second request ends it', denied.budgets.length === 2 && denied.got?.outcome === 'denial');
    const refusedAfter = await run(900_000, [600_000], 3, () => { throw refused(); });
    check('refusals after an expiry → the expiry is the verdict (the host did see a request)', refusedAfter.got instanceof GoogleKnockExpiredError);
  }

  console.log('\n=== a meeting that does not admit browser guests ===');
  {
    const answering = async (body: string) => {
      let onResponse: ((r: any) => void) | undefined;
      const p: any = {
        on: (_: string, fn: (r: any) => void) => { onResponse = fn; },
        locator: () => ({ first: () => ({ isVisible: async () => false }) }),
      };
      watchGoogleJoinRefusal(p);
      let knocks = 0;
      const err = await knockUntilGoogleAccepts(p, 900_000, async () => {
        knocks++;
        onResponse!({ status: () => 403, url: () => 'https://meet.google.com/$rpc/x.MeetingSpaceService/ResolveMeetingSpace', text: async () => body });
        await throwIfGoogleJoinRefused(p, 'test');
        return true;
      }, Date.now, { ...fast, maxKnocks: 3 }).catch((e) => e);
      return { err, knocks };
    };
    const blocked = await answering(`\x08\x07\x12QThe requester ${GOOGLE_GUEST_BLOCKED} they are joining from`);
    check('guest-blocked → one knock, typed denial', blocked.knocks === 1 && blocked.err instanceof GoogleJoinRefusedError && blocked.err.guestBlocked && blocked.err.outcome === 'denial', `knocks=${blocked.knocks}`);
    check('… its message carries no respawn marker and names the setting',
      !blocked.err.message.includes(GOOGLE_JOIN_REFUSED) && /does not admit guests joining from a browser/.test(blocked.err.message), blocked.err.message);
    const flaky = await answering('\x08\x07\x12"The caller does not have permission');
    check('the flaky refusal still re-knocks and keeps its marker', flaky.knocks === 3 && flaky.err.message.startsWith(GOOGLE_JOIN_REFUSED), `knocks=${flaky.knocks}`);
  }

  console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
  process.exit(failed > 0 ? 1 : 0);
})();
