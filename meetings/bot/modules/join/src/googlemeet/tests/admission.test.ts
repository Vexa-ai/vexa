/**
 * The wait after the knock: an unanswered knock Meet ended, a knock Meet refused, and what is reported
 * to the control plane on the way.
 */
import {
  resetEscalation, triggerEscalation, settleEscalationAtLobby, wasEscalationTriggered,
} from "../../shared/escalation";
import { waitForGoogleMeetingAdmission } from "../admission";
import { checkForGoogleKnockExpired, checkForWaitingRoomIndicators } from "../admission-signals";
import { setHooks } from "../../_host";
import {
  GoogleJoinRefusedError, GOOGLE_JOIN_REFUSED, watchGoogleJoinRefusal, checkForGoogleJoinRefused,
} from "../refusal";
import { check, mockPage, outcomeOf, finish } from "./admission-page";

(async () => {
  console.log('\n=== Meet ended the knock unanswered ("No one responded", lobby test 27 Oct 2026) ===');

  // 12. About 10 min into an unanswered knock Meet replaces the lobby with "No one responded to
  //     your request to join the call" (plus a "Return to home screen" button), then redirects
  //     to workspace.google.com. Pre-fix neither matched anything: the wait ran to its 900 s
  //     budget and threw join_failure "no meeting indicators found", which join-evidence
  //     attributes to us (system_fault). It is the host not answering: lobby_timeout.
  {
    resetEscalation();
    const page = mockPage(['text=No one responded to your request to join', 'button:has-text("Return to home screen")']);
    const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 20_000, {} as any));
    check('"No one responded" screen → AdmissionError(\'lobby_timeout\')', got === 'AdmissionError:lobby_timeout', true, got);
  }
  {
    resetEscalation();
    const page = mockPage([], false, [], 'https://workspace.google.com/products/meet/');
    const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 20_000, {} as any));
    check('redirected to workspace.google.com → AdmissionError(\'lobby_timeout\')', got === 'AdmissionError:lobby_timeout', true, got);
  }
  // Controls: a sign-in redirect and a normal lobby are NOT an expired knock.
  await check(
    'accounts.google.com page → not an expired knock (control)',
    (await checkForGoogleKnockExpired(mockPage([], false, [], 'https://accounts.google.com/signin'))) === null,
    true,
  );
  await check(
    'normal lobby ("Asking to be let in" + "Return to home screen") → not an expired knock (control)',
    (await checkForGoogleKnockExpired(mockPage(['text=Asking to be let in', 'button:has-text("Return to home screen")']))) === null,
    true,
  );

  console.log('\n=== one time budget, and a lobby that was seen stays seen ===');
  {
    // A clock that moves only when the bot waits; the lobby text is on screen while lobbyAt(ms) says so.
    const waitWith = async (lobbyAt: (ms: number) => boolean) => {
      resetEscalation();
      const visible: string[] = [];
      const page = mockPage(visible);
      const realNow = Date.now;
      let now = 0;
      const show = () => { visible.length = 0; if (lobbyAt(now)) visible.push('text=Asking to be let in'); };
      show();
      page.waitForTimeout = async (ms: number) => { now += ms; show(); };
      Date.now = () => now;
      try {
        const err: any = await waitForGoogleMeetingAdmission(page, 600_000, {} as any).catch((e) => e);
        return { outcome: err?.outcome, now };
      } finally { Date.now = realNow; resetEscalation(); }
    };
    // Asking for a person's help adds 5 minutes, once, to any wait.
    const LIMIT = 600_000 + 5 * 60_000 + 4_000;
    const late = await waitWith((ms) => ms >= 400_000);
    check('a lobby that shows up late waits only the time that is left', late.outcome === 'lobby_timeout' && late.now <= LIMIT, true, JSON.stringify(late));
    const gone = await waitWith((ms) => ms < 890_000);
    check('a lobby seen from the start and gone at the last look → lobby_timeout', gone.outcome === 'lobby_timeout', true, JSON.stringify(gone));
    const flicker = await waitWith((ms) => ms >= 100_000 && ms < 890_000 && ms % 4_000 === 0);
    check('a lobby that came late, flickers and is gone at the last look → lobby_timeout', flicker.outcome === 'lobby_timeout', true, JSON.stringify(flicker));
    const never = await waitWith(() => false);
    check('no lobby at any time → join_failure (control)', never.outcome === 'join_failure', true, JSON.stringify(never));
  }

  console.log('\n=== the waiting room is reported: is the request for help over? ===');
  {
    const statesOf = async (visible: string[]) => {
      resetEscalation();
      const states: string[] = [];
      setHooks({ onState: (s, d) => { states.push(d?.reason ? `${s}(${d.reason})` : s); } });
      const page = mockPage(visible);
      let polls = 0;
      page.waitForTimeout = async () => { if (++polls === 3) visible.push('text=Asking to be let in'); if (polls === 6) visible.push('text=denied your request'); };
      await waitForGoogleMeetingAdmission(page, 20_000, {} as any).catch(() => {});
      setHooks({});
      return states.join(' ');
    };
    const prompt = 'text=take notes for me';
    const over = await statesOf([prompt, 'text=Asking to be let in']);
    check('a consent prompt over the waiting room → asked for once the waiting room is reported',
      over === 'awaiting_admission needs_human_help(consent_required)', true, over);
    const late = await statesOf([prompt]);
    check('asked for before the waiting room shows → asked again after it is reported',
      late === 'needs_human_help(consent_required) awaiting_admission needs_human_help(consent_required)', true, late);
    const plain = await statesOf([]);
    check('no prompt → only the waiting room', plain === 'awaiting_admission', true, plain);
    resetEscalation();
    await triggerEscalation({}, 'unknown_blocking_state');
    await settleEscalationAtLobby({});
    check('a request the waiting room ended → a later blocker may ask again', wasEscalationTriggered(), false);
  }

  console.log('\n=== Meet refused the knock ("You can\'t join this video call") ===');

  // 13. Right after "Ask to join" Meet answers CreateMeetingDevice with 403 and shows "You can't join
  //     this video call" plus "Return to home screen". Pre-fix that button read as the waiting room:
  //     awaiting_admission, then 900 s of polling a page with nothing behind it (join_failure
  //     "no meeting indicators found", attributed system_fault). It is Meet refusing the join.
  const REFUSED_COPY = "text=You can't join this video call";
  {
    resetEscalation();
    const page = mockPage([REFUSED_COPY, 'button:has-text("Return to home screen")']);
    const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 20_000, {} as any));
    check('"You can\'t join this video call" + "Return to home screen" → AdmissionError(\'denial\')', got === 'AdmissionError:denial', true, got);
    const err = await waitForGoogleMeetingAdmission(mockPage([REFUSED_COPY, 'button:has-text("Return to home screen")']), 20_000, {} as any).catch((e) => e);
    check('… typed GoogleJoinRefusedError naming google_meet_join_refused', err instanceof GoogleJoinRefusedError && err.message.startsWith(GOOGLE_JOIN_REFUSED), true, String(err?.message));
  }
  // The same page must never report awaiting_admission first (the host has nothing to admit).
  {
    resetEscalation();
    const states: string[] = [];
    setHooks({ onState: (s) => { states.push(s); } });
    const page = mockPage([REFUSED_COPY, 'button:has-text("Return to home screen")']);
    await waitForGoogleMeetingAdmission(page, 20_000, {} as any).catch(() => {});
    setHooks({});
    check('refused knock → no awaiting_admission state reported', states.includes('awaiting_admission'), false, JSON.stringify(states));
  }
  // The refusal screen can render between a poll's refusal check and its waiting-room check (live,
  // b-v2a-4, 29 Oct 17:04:52Z): the waiting-room predicate itself must not read it as the lobby.
  await check(
    'refusal screen ("You can\'t join" + "Return to home screen") → not the waiting room',
    await checkForWaitingRoomIndicators(mockPage([REFUSED_COPY, 'button:has-text("Return to home screen")'])),
    false,
  );
  await check(
    'normal lobby ("Asking to be let in" + "Return to home screen") → waiting room (control)',
    await checkForWaitingRoomIndicators(mockPage(['text=Asking to be let in', 'button:has-text("Return to home screen")'])),
    true,
  );
  // The typographic apostrophe Meet also uses.
  {
    resetEscalation();
    const page = mockPage(['text=You can’t join this video call']);
    const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 20_000, {} as any));
    check('"You can’t join" (typographic apostrophe) → AdmissionError(\'denial\')', got === 'AdmissionError:denial', true, got);
  }
  // The network signal alone (screen already gone): CreateMeetingDevice 403, then the 60 s redirect
  // to workspace.google.com, where no waiting-room or admission indicator matches and the wait would
  // run its whole budget. The refusal must end it: no request ever reached the host.
  {
    resetEscalation();
    const listeners: ((r: any) => void)[] = [];
    const page = mockPage([], false, [], 'https://workspace.google.com/products/meet/');
    page.on = (ev: string, fn: (r: any) => void) => { if (ev === 'response') listeners.push(fn); };
    watchGoogleJoinRefusal(page);
    for (const fn of listeners) fn({ status: () => 403, url: () => 'https://meet.google.com/$rpc/google.rtc.meetings.v1.MeetingDeviceService/CreateMeetingDevice' });
    const err = await waitForGoogleMeetingAdmission(page, 20_000, {} as any).catch((e) => e);
    check('CreateMeetingDevice 403 + workspace redirect → refused, not lobby_timeout', err instanceof GoogleJoinRefusedError, true, `${err?.name}: ${err?.message}`);
    check('… evidence names the 403', /CreateMeetingDevice answered HTTP 403/.test(err?.message || ''), true, String(err?.message));
  }
  // The same refusal one step earlier: ResolveMeetingSpace answers 403 during the lobby load, before
  // any click (harness 29 Oct; self-hosted meeting 121's log). A 404 there is a code that does not exist.
  {
    const listeners: ((r: any) => void)[] = [];
    const page = mockPage([]);
    page.on = (ev: string, fn: (r: any) => void) => { if (ev === 'response') listeners.push(fn); };
    watchGoogleJoinRefusal(page);
    for (const fn of listeners) fn({ status: () => 403, url: () => 'https://meet.google.com/$rpc/google.rtc.meetings.v1.MeetingSpaceService/ResolveMeetingSpace' });
    const why = await checkForGoogleJoinRefused(page);
    await check('ResolveMeetingSpace 403 on lobby load → refused, evidence names the call', why === 'ResolveMeetingSpace answered HTTP 403', true, String(why));
  }
  {
    const listeners: ((r: any) => void)[] = [];
    const page = mockPage([]);
    page.on = (ev: string, fn: (r: any) => void) => { if (ev === 'response') listeners.push(fn); };
    watchGoogleJoinRefusal(page);
    for (const fn of listeners) fn({ status: () => 404, url: () => 'https://meet.google.com/$rpc/google.rtc.meetings.v1.MeetingSpaceService/ResolveMeetingSpace' });
    await check('ResolveMeetingSpace 404 (no such meeting) → not a refusal (control)', (await checkForGoogleJoinRefused(page)) === null, true);
  }
  // Controls: other responses and the normal lobby are not a refusal.
  {
    const listeners: ((r: any) => void)[] = [];
    const page = mockPage(['text=Asking to be let in', 'button:has-text("Return to home screen")']);
    page.on = (ev: string, fn: (r: any) => void) => { if (ev === 'response') listeners.push(fn); };
    watchGoogleJoinRefusal(page);
    for (const fn of listeners) fn({ status: () => 200, url: () => 'https://meet.google.com/$rpc/google.rtc.meetings.v1.MeetingDeviceService/CreateMeetingDevice' });
    for (const fn of listeners) fn({ status: () => 403, url: () => 'https://meet.google.com/$rpc/google.rtc.meetings.v1.SomethingElse/Get' });
    await check('normal lobby + CreateMeetingDevice 200 + an unrelated 403 → not refused (control)', (await checkForGoogleJoinRefused(page)) === null, true);
  }

  finish();
})();
