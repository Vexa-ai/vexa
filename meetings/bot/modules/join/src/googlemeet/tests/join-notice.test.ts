/**
 * The prompts Meet puts over the call: a notes notice is answered with "Join now", a recording notice
 * only when the launch allows it, and a prompt without that button holds the bot and asks for a person.
 */
import { hasConsentPrompt, acknowledgeJoinNotice } from "../join-notice";
import { checkForGoogleAdmissionIndicators } from "../admission-signals";
import { resetEscalation } from "../../shared/escalation";
import { waitForGoogleMeetingAdmission } from "../admission";
import { setHooks } from "../../_host";
import { check, mockPage, notice, outcomeOf, type Dialog, finish } from "./admission-page";

(async () => {
  console.log('\n=== Gemini "take notes" consent gate (#454 / issue #429) ===');

  // 9. Detector fires on the consent prompt copy.
  await check(
    'consent prompt visible → hasConsentPrompt = true',
    await hasConsentPrompt(mockPage(['text=take notes for me'])),
    true,
  );
  await check(
    'no consent prompt → hasConsentPrompt = false',
    await hasConsentPrompt(mockPage([])),
    false,
  );

  // 10. THE #429 BUG — meeting controls (real participant tiles) visible BEHIND
  //    the consent dialog must NOT read as admitted; the bot is not truly in the
  //    call until a human accepts/declines.
  await check(
    'consent prompt + participant tiles → admission SUPPRESSED (no false ACTIVE)',
    await checkForGoogleAdmissionIndicators(
      mockPage(['text=take notes for me'], false, ['John Doe']),
    ),
    false,
  );

  // 11. CONTROL — same participant tiles without the consent prompt → admitted.
  await check(
    'participant tiles, no consent prompt → admitted (control)',
    await checkForGoogleAdmissionIndicators(mockPage([], false, ['John Doe'])),
    true,
  );

  console.log('\n=== Meet join notices: "Join now" (#1251, #1727; the exception to #429) ===');

  // Live copy: the Gemini notice, and another notetaker's (#1727).
  const GEMINI = 'Gemini is taking notes in this call';
  const SHARED = 'Your call audio and video will be shared with Read AI';

  // 12a/b. A notice (Leave / Join now) over the call → the bot clicks "Join now", the dialog closes, and
  //        the participant tiles behind it now read as admitted.
  for (const text of [GEMINI, SHARED]) {
    const clicks: string[] = [];
    const page = mockPage([notice(text)], false, ['John Doe'], undefined, clicks);
    await check(`"${text}" → detected as a prompt`, await hasConsentPrompt(mockPage([notice(text)])), true);
    await check('… admitted after "Join now"', await checkForGoogleAdmissionIndicators(page), true);
    await check('… one click, "Join now" inside that notice', clicks.length === 1 && clicks[0] === text, true, JSON.stringify(clicks));
  }
  // 12c. CONTROL — a prompt with no "Join now" ("take notes for me" asks to START notes) is not
  //      clicked and still suppresses admission for a human (#429 holds there).
  {
    const clicks: string[] = [];
    const page = mockPage(['text=take notes for me'], false, ['John Doe'], undefined, clicks);
    await check('"take notes for me" (no Join now) → nothing clicked', await acknowledgeJoinNotice(page), false);
    await check('… and admission stays suppressed', await checkForGoogleAdmissionIndicators(page), false);
    await check('… no click at all', clicks.length === 0, true, JSON.stringify(clicks));
  }
  // 12d. CONTROL — the pre-join screen's own "Join now" (not inside a notice) is never matched.
  await check(
    'pre-join "Join now" outside any notice → not a join notice',
    await acknowledgeJoinNotice(mockPage(['button:has-text("Join now")'])),
    false,
  );
  // 12e. The waiting loop answers the notice too, then admits.
  {
    resetEscalation();
    const clicks: string[] = [];
    const page = mockPage([notice(GEMINI)], false, ['John Doe'], undefined, clicks);
    const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 20_000, {} as any));
    check('waitForGoogleMeetingAdmission with a Gemini notice → resolved (admitted)', got === 'resolved', true, got);
  }

  console.log('\n=== the notice is up while the lobby text still shows behind it ===');

  // 12f. Meet leaves "Please wait until a meeting host brings you into the call" rendered, dimmed,
  //      behind a join notice. `noticePage` plays it: the lobby, the notice once the host
  //      admits the bot, and neither once the notice is answered.
  const LOBBY_BEHIND = 'text="Please wait until a meeting host brings you into the call"';
  const noticePage = (text: string, clicks: string[], lobby: string[] = [LOBBY_BEHIND], opensAfterMs = 10_000) => {
    const visible: (string | Dialog)[] = [...lobby];
    const page = mockPage(visible, false, ['John Doe'], undefined, clicks);
    const locator = page.locator;
    // Answering the notice clears the lobby text behind it too.
    page.locator = (sel: string) => { if (clicks.length) visible.length = 0; return locator(sel); };
    let opensIn = opensAfterMs;
    if (opensIn === 0) visible.push(notice(text));
    page.waitForTimeout = async (ms: number) => {
      skewMs += ms;
      opensIn -= ms;
      if (opensIn <= 0 && opensIn > -ms) visible.push(notice(text));
    };
    return page;
  };
  // The waits below run on the page's own clock.
  const realNow = Date.now;
  let skewMs = 0;
  Date.now = () => realNow() + skewMs;
  const TRANSCRIBED = 'This video call is being transcribed';
  const RECORDED = 'This video call is being recorded';
  // One dialog can say both: notes being taken or sharing with a notetaker decides, and the bot clicks.
  const COMBINED = [
    'This video call is being recorded for Gemini',
    'This video call is being recorded and Gemini is taking notes',
    'Gemini is taking notes. A transcript is saved to the organizer\'s Drive',
    'This video call is being transcribed. The transcript will be shared with the host',
    'Your call audio and video will be shared with Read AI. RECORDING IS ON',
    'Gemini is taking notesRecording is on',   // adjacent blocks: textContent joins them with no space
  ];
  for (const [text, config] of [
    [GEMINI, {}],
    [SHARED, {}],
    ...COMBINED.map((t) => [t, {}] as const),
    ...[TRANSCRIBED, RECORDED, ...COMBINED].map((t) => [t, { acceptRecordingNotice: true }] as const),
  ] as const) {
    resetEscalation();
    const clicks: string[] = [];
    const got = await outcomeOf(waitForGoogleMeetingAdmission(noticePage(text, clicks), 60_000, config as any));
    await check(`"${text}" over the lobby text → admitted`, got === 'resolved', true, got);
    await check('… with one click, "Join now" inside that notice', clicks.length === 1 && clicks[0] === text, true, JSON.stringify(clicks));
  }
  // 12g. Being recorded or transcribed by Meet is the operator's to accept: without the setting the bot
  //      clicks nothing, asks for a person, and ends with the notice as the reason. The same whether the
  //      notice comes over the lobby text, with no lobby at all, or is there from the start. A lobby the
  //      bot saw is reported before the person is asked for; one it did not see is never reported.
  for (const text of [TRANSCRIBED, RECORDED]) {
    for (const [where, lobby, opensAfterMs] of [
      ['over the lobby text', [LOBBY_BEHIND], 10_000],
      ['with no lobby, after 10 s', [], 10_000],
      ['with no lobby, after 20 s', [], 20_000],
      ['with no lobby, from the start', [], 0],
      ['over the lobby text, from the start', [LOBBY_BEHIND], 0],
    ] as [string, string[], number][]) {
      resetEscalation();
      const clicks: string[] = [];
      const states: string[] = [];
      setHooks({ onState: (s: string, d?: any) => { states.push(d?.reason ? `${s}:${d.reason}` : s); } } as any);
      let message = '';
      const page = noticePage(text, clicks, lobby, opensAfterMs);
      // Nobody is in the call until the notice is up: with no lobby the page is still loading.
      const locator = page.locator;
      let elapsed = 0;
      const wait = page.waitForTimeout;
      page.waitForTimeout = async (ms: number) => { elapsed += ms; await wait(ms); };
      page.locator = (sel: string) => sel === '[data-participant-id]' && elapsed < opensAfterMs
        ? { ...locator(sel), evaluateAll: async () => [] } : locator(sel);
      const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 60_000, {} as any).catch((e) => { message = e.message; throw e; }));
      setHooks({});
      await check(`"${text}" ${where}, no setting → ends as a denial that names the notice and the setting`,
        got === 'AdmissionError:denial' && message.startsWith('google_meet_recording_notice:') && message.includes('VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE'), true, `${got} ${message}`);
      await check('… nothing was clicked', clicks.length === 0, true, JSON.stringify(clicks));
      // 20 s of a page that shows nothing has already asked, for its own reason.
      const why = opensAfterMs > 10_000 ? 'unknown_blocking_state' : 'consent_required';
      const expected = [...(lobby.length ? ['awaiting_admission'] : []), `needs_human_help:${why}`];
      await check(`… and the reports are ${expected.join(', ')}`, JSON.stringify(states) === JSON.stringify(expected), true, JSON.stringify(states));
    }
  }
  // A notes notice and a recording-only notice up at once, in either order: the bot answers the notes one,
  // leaves the other as it is, and joins. Over the lobby text it is let in on a later pass, with the
  // recording notice still up.
  for (const [order, both] of [['notes first', [GEMINI, RECORDED]], ['recording first', [RECORDED, GEMINI]]] as const) {
    for (const behind of [[], [LOBBY_BEHIND]]) {
      resetEscalation();
      const clicks: string[] = [];
      const states: string[] = [];
      setHooks({ onState: (s: string) => { states.push(s); } } as any);
      const visible: (string | Dialog)[] = [...behind, ...both.map(notice)];
      const page = mockPage(visible, false, ['John Doe'], undefined, clicks);
      page.waitForTimeout = async (ms: number) => {
        skewMs += ms;
        if (clicks.length && visible[0] === LOBBY_BEHIND) visible.shift();
      };
      const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 60_000, {} as any));
      setHooks({});
      const where = `${order}${behind.length ? ', over the lobby text' : ''}`;
      await check(`both notices up (${where}), no setting → admitted`, got === 'resolved', true, got);
      await check('… one click, on the notes notice', clicks.length === 1 && clicks[0] === GEMINI, true, JSON.stringify(clicks));
      await check('… and no person was asked for', !states.includes('needs_human_help'), true, JSON.stringify(states));
      // The recording notice goes; one that comes up later is alone and holds as ever.
      visible.length = 0;
      await hasConsentPrompt(page);
      visible.push(notice(RECORDED));
      await check('… a recording notice that comes up later holds', await hasConsentPrompt(page), true);
    }
    const clicks: string[] = [];
    await acknowledgeJoinNotice(mockPage(both.map(notice), false, [], undefined, clicks), true);
    await check(`both notices up (${order}), setting on → the recording notice is answered`, clicks.join() === RECORDED, true, JSON.stringify(clicks));
  }
  // A notes notice stays one when only a label names the recording.
  {
    const clicks: string[] = [];
    const page = mockPage([{ ...notice(GEMINI), label: 'Recording is on' }], false, ['John Doe'], undefined, clicks);
    await check('a notes notice whose label names the recording, no setting → "Join now"',
      await acknowledgeJoinNotice(page) && clicks.length === 1, true, JSON.stringify(clicks));
  }
  // What the notice says is read again right before the click, and what it says only in a label counts.
  for (const [what, dialog] of [
    ['a notes notice that turns into a recording one while its button is covered', { ...notice(GEMINI), becomes: RECORDED }],
    ['a notice whose label alone names the recording', { ...notice('Before you join'), label: 'Recording is on' }],
  ] as const) {
    const clicks: string[] = [];
    await check(`${what}, no setting → no click`, await acknowledgeJoinNotice(mockPage([dialog], false, ['John Doe'], undefined, clicks)), false);
    await check('… nothing was clicked', clicks.length === 0, true, JSON.stringify(clicks));
  }
  // A lobby that shows late waits as long for the person it asked for as one that was there at once.
  {
    const NEVER = 'text=Asking to be let in';
    resetEscalation();
    const visible: string[] = [];
    const page = mockPage(visible);
    const begun = Date.now();
    page.waitForTimeout = async (ms: number) => { skewMs += ms; if (!visible.length && Date.now() - begun > 4_000) visible.push(NEVER); };
    const got = await outcomeOf(waitForGoogleMeetingAdmission(page, 60_000, {} as any));
    await check('a late waiting room, help asked for → five more minutes', Date.now() - begun > 5 * 60_000 && got !== 'resolved', true, `${got} after ${(Date.now() - begun) / 1000}s`);
  }
  resetEscalation();
  await check('an in-call "being recorded" dialog without "Join now" does not hold admission',
    await checkForGoogleAdmissionIndicators(mockPage([{ text: RECORDED, joinNow: false }], false, ['John Doe'])), true);
  // 12h. CONTROL — a plain lobby is still a lobby with the setting on.
  {
    const clicks: string[] = [];
    const got = await outcomeOf(waitForGoogleMeetingAdmission(mockPage([LOBBY_BEHIND], false, [], undefined, clicks), 0, { acceptRecordingNotice: true } as any));
    await check('plain lobby, setting on → lobby_timeout, no click', got === 'AdmissionError:lobby_timeout' && clicks.length === 0, true, got);
  }
  Date.now = realNow;

  finish();
})();
