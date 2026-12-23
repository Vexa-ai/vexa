/**
 * Regression guard for the Google Meet admission detector.
 *
 * 1. #471 false-reject (FIXED): the "Asking to be let in" waiting screen shows
 *    a "Return to home screen" button. It used to be a googleRejectionIndicator,
 *    so `checkForGoogleRejection` classified a normal waiting screen as a host
 *    denial in ~4s (`awaiting_admission_rejected`) — the bot never waited for
 *    the host. Ported from Vexa-ai/vexa#471 (@priitvimberg): the button is now
 *    a WAITING indicator; genuine denials are still caught by the
 *    "denied your request" text patterns.
 *
 * 2. #444 conflation (STILL OPEN, narrowed by #471): googleRejectionIndicators
 *    keeps generic error-page affordances ("Try again", "Retry", "Go back",
 *    "Access denied", …) that also render on Google's bot-block / invalid-state
 *    pages, so a Google-side BLOCK is still thrown as "denial". The CONFLATION
 *    case below documents that remaining bug; when a block/error-vs-denial
 *    distinction lands (à la the Zoom zoom_requires_rtms detector), flip it.
 *
 * 3. #429 Gemini consent gate (Vexa-ai/vexa#454, @thatditsyboy): the
 *    "take notes for me" consent prompt is a pre-admission gate — meeting
 *    controls are visible behind it, so the bot false-reported ACTIVE with 0
 *    transcriptions. `hasConsentPrompt` detects it and
 *    `checkForGoogleAdmissionIndicators` suppresses the admitted signal.
 *
 * 4. #840 denial-vs-captcha (FIXED): Google Meet loads reCAPTCHA Enterprise
 *    INVISIBLY on every join (a background scoring frame), so a `/recaptcha/`
 *    frame sits on the HOST DENIAL screen too. The old detector read frame-URL
 *    presence as "a captcha is on screen" and suppressed the denial forever —
 *    one production meeting looped `"reCAPTCHA present alongside rejection
 *    indicator … staying for solve"` every 2s and never left `awaiting_admission`.
 *    Now: explicit host-denial copy wins over any captcha, only a VISIBLE
 *    challenge-sized widget counts as a challenge, and the stay-for-solve wager
 *    expires (CAPTCHA_SOLVE_GRACE_MS).
 *
 * This test feeds the detectors a fabricated DOM for each scenario (no browser,
 * no live meeting, no Google).
 *
 * Run: npx tsx src/googlemeet/admission.test.ts
 */

// Namespace import on purpose: this file must also RUN against the pre-#840
// module (which has no CAPTCHA_SOLVE_GRACE_MS) to demonstrate red→green.
import * as admission from './admission';
import { AdmissionError } from '../shared/admission';
import { resetEscalation, settleEscalationAtLobby, triggerEscalation, wasEscalationTriggered } from '../shared/escalation';
const {
  checkForGoogleRejection,
  checkForWaitingRoomIndicators,
  checkForGoogleAdmissionIndicators,
  hasConsentPrompt,
  acknowledgeJoinNotice,
  waitForGoogleMeetingAdmission,
  checkForGoogleKnockExpired,
} = admission;
import {
  GoogleJoinRefusedError, GOOGLE_JOIN_REFUSED, watchGoogleJoinRefusal, checkForGoogleJoinRefused,
} from './refusal';
import { googleRecordingNoticeLabelSelector, googleRecordingNoticeText, googleNoticeDialogSelector } from './selectors';
import { setHooks } from '../_host';
const GRACE_MS: number = (admission as any).CAPTCHA_SOLVE_GRACE_MS ?? 120_000;

/**
 * Minimal Playwright-Page stand-in. `visible` = the selectors that resolve
 * isVisible()===true on this page; `captcha` = the reCAPTCHA shape on the page;
 * `participantLabels` = aria-labels returned for [data-participant-id] tiles
 * (drives countRealParticipantTiles). Matches exactly the surface the admission
 * detectors use.
 *
 *   false        — no reCAPTCHA anywhere.
 *   'invisible'  — reCAPTCHA Enterprise's background scoring frame: a
 *                  `/recaptcha/` FRAME exists, its iframe element is
 *                  display:none (isVisible false, no box). This is what sits on
 *                  a real Google Meet page — including the denial screen (#840).
 *   'live'       — an actual challenge: a visible, challenge-sized iframe
 *                  (bframe, 400x580) a human/agent can solve.
 */
type CaptchaMode = false | 'invisible' | 'live';
const RECAPTCHA_IFRAME = 'iframe[src*="recaptcha"]';

/** A dialog on the page: its whole text, and whether it offers "Join now". */
type Dialog = { text: string; joinNow: boolean; label?: string; becomes?: string };
const notice = (text: string): Dialog => ({ text, joinNow: true });

function mockPage(visible: (string | Dialog)[], captcha: CaptchaMode = false, participantLabels: string[] = [], url = 'https://meet.google.com/abc-defg-hij', clicks: string[] = []): any {
  const captchaIframes: { visible: boolean; box: { x: number; y: number; width: number; height: number } | null }[] =
    captcha === 'live' ? [{ visible: true, box: { x: 300, y: 120, width: 400, height: 580 } }]
      : captcha === 'invisible' ? [{ visible: false, box: null }]
        : [];
  const iframeEl = (i: number) => ({
    isVisible: async () => !!captchaIframes[i]?.visible,
    boundingBox: async () => captchaIframes[i]?.box ?? null,
    getAttribute: async () => null,
  });
  const dialogs = () => visible.filter((v): v is Dialog => typeof v !== 'string');
  // A notice's dialogs, narrowed by text as Playwright's filter() does; a click names the dialog it hit.
  const notices = (keep: (d: Dialog) => boolean): any => ({
    filter: ({ hasText, hasNotText }: { hasText?: RegExp; hasNotText?: RegExp }) =>
      notices((d) => keep(d) && (!hasText || hasText.test(d.text)) && !(hasNotText && hasNotText.test(d.text))),
    locator: () => ({
      first: () => ({
        isVisible: async () => dialogs().some((d) => d.joinNow && keep(d)),
        click: async (opts?: { trial?: boolean }) => {
          const hit = dialogs().find((d) => d.joinNow && keep(d));
          if (!hit) throw new Error('no such dialog');
          if (opts?.trial) { if (hit.becomes) hit.text = hit.becomes; return; }
          clicks.push(hit.text);
          visible.splice(visible.indexOf(hit), 1);
        },
      }),
    }),
  });
  const inDialog = (sel: string) => {
    const m = /^\[role="dialog"\]:has-text\("(.+)"\)$/.exec(sel);
    return !!m && dialogs().some((d) => d.text.toLowerCase().includes(m[1].toLowerCase()));
  };
  return {
    locator: (sel: string) => sel === googleNoticeDialogSelector ? notices(() => true)
      : sel === googleRecordingNoticeLabelSelector ? notices((d) => googleRecordingNoticeText.test(d.label ?? '')) : sel === RECAPTCHA_IFRAME
      ? {
        first: () => iframeEl(0),
        nth: (i: number) => iframeEl(i),
        count: async () => captchaIframes.length,
        evaluateAll: async () => [],
      }
      : {
        first: () => ({
          isVisible: async () => visible.includes(sel) || inDialog(sel),
          getAttribute: async () => null,
          click: async () => { clicks.push(sel); },
        }),
        count: async () => (visible.includes(sel) ? 1 : 0),
        evaluateAll: async () => participantLabels,
      },
    mouse: { move: async () => {} },
    url: () => url,
    screenshot: async () => {},
    waitForTimeout: async (_ms: number) => {},
    frames: () => (captcha
      ? [{ url: () => 'https://meet.google.com/' }, { url: () => 'https://www.google.com/recaptcha/enterprise/anchor?ar=1' }]
      : [{ url: () => 'https://meet.google.com/' }]),
  };
}

let passed = 0, failed = 0;
async function check(name: string, actual: boolean, expected: boolean, detail?: string) {
  if (actual === expected) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name} (expected ${expected}, got ${detail ?? actual})`); failed++; }
}

/**
 * Outcome of a shipped admission wait, with a WATCHDOG: if no verdict lands within
 * `watchdogMs` the wait is still polling — which is exactly the #840 failure mode
 * (`awaiting_admission` forever), so it must read as a distinct, failing outcome.
 */
async function outcomeOf(run: Promise<unknown>, watchdogMs = 10_000): Promise<string> {
  const watchdog = new Promise<string>(resolve => {
    const t = setTimeout(() => resolve('NO-VERDICT (still polling after watchdog)'), watchdogMs);
    (t as any).unref?.();
  });
  return Promise.race([
    run.then(
      () => 'resolved',
      (e: any) => (e instanceof AdmissionError ? `AdmissionError:${e.outcome}` : `Error:${e.message}`),
    ),
    watchdog,
  ]);
}

(async () => {
  console.log('\n=== Google Meet rejection detector — #471 fix + remaining #444 conflation ===');

  // 1. #471 FIXED — the waiting screen's "Return to home screen" button alone is
  //    NOT a denial anymore. Before the fix this false-rejected in ~4s.
  await check(
    '#471 waiting screen ("Return to home screen", no denial text) → NOT a denial (fixed)',
    await checkForGoogleRejection(mockPage(['button:has-text("Return to home screen")'])),
    false,
  );

  // 1b. #471 — the button now counts as a WAITING indicator, so the polling loop
  //     keeps treating the screen as a lobby instead of an unknown state.
  await check(
    '#471 "Return to home screen" → recognized as waiting-room indicator',
    await checkForWaitingRoomIndicators(mockPage(['button:has-text("Return to home screen")'])),
    true,
  );

  // 2. REMAINING #444 CONFLATION — a Google ERROR/BLOCK page's "Try again"
  //    affordance (no host-denial text, no live challenge) is still classified as
  //    a denial. #471 narrowed the conflation but did not close it; flip this to
  //    `false` when a block/error-vs-denial distinction lands.
  await check(
    'CONFLATION (#444, still open): Google error/block page ("Try again") → reported as DENIAL (the remaining bug)',
    await checkForGoogleRejection(mockPage(['button:has-text("Try again")'])),
    true, // current buggy behavior — a non-host-rejection is thrown as "denial" → awaiting_admission_rejected
  );

  // 3. CONTRAST — a genuine host denial. SHOULD be a rejection (correct).
  await check(
    'genuine host denial ("denied your request") → rejection (correct)',
    await checkForGoogleRejection(mockPage(['text=denied your request'])),
    true,
  );

  // 4. GUARD — a LIVE reCAPTCHA challenge alongside an AMBIGUOUS error affordance:
  //    treated as bot-detection, NOT a denial (keeps the bot on the page for a
  //    human solve). NEGATIVE CONTROL (a) for #840 — must never regress.
  await check(
    'NEG-CTRL (a): live reCAPTCHA + "Try again", no denial copy → NOT a denial (stay-for-solve preserved)',
    await checkForGoogleRejection(mockPage(['button:has-text("Try again")'], 'live')),
    false,
  );

  // 5. CLEAN lobby — no rejection text at all → not a rejection (correct).
  await check(
    'clean waiting-room (no rejection text) → not a rejection (correct)',
    await checkForGoogleRejection(mockPage([])),
    false,
  );

  console.log('\n=== #840 — host denial vs. reCAPTCHA (production page) ===');

  // 6. THE #840 BUG — the exact prod page: host denial copy ("denied your
  //    request") on a page that ALSO carries Meet's invisible reCAPTCHA
  //    Enterprise scoring frame. Pre-fix this returned false forever (the 2s
  //    "staying for solve" loop, meeting stuck awaiting_admission).
  await check(
    '#840 host denial + invisible reCAPTCHA scoring frame → REJECTED (explicit denial wins)',
    await checkForGoogleRejection(mockPage(['text=denied your request'], 'invisible')),
    true,
  );

  // 6b. Same rule against a LIVE challenge: solving a captcha cannot undo a host's
  //     "no", so explicit denial copy still wins.
  await check(
    '#840 host denial + LIVE reCAPTCHA challenge → REJECTED (explicit denial still wins)',
    await checkForGoogleRejection(mockPage(['text=denied your request'], 'live')),
    true,
  );

  // 6c. Other explicit denial copy, same page shape.
  await check(
    '#840 "weren’t allowed to join" + invisible reCAPTCHA → REJECTED',
    await checkForGoogleRejection(mockPage(['text=weren’t allowed to join'], 'invisible')),
    true,
  );

  // 6c-bis. Order-independence: the denial screen also carries the generic "Try again"
  //     affordance. The explicit-denial pass runs first, so the verdict does not depend
  //     on where each selector sits in googleRejectionIndicators.
  await check(
    '#840 denial copy + "Try again" + live challenge → REJECTED (explicit pass runs first)',
    await checkForGoogleRejection(
      mockPage(['text=denied your request', 'button:has-text("Try again")'], 'live'),
    ),
    true,
  );

  // 6d. NEGATIVE CONTROL (b) — a plain denial with no captcha at all still rejects.
  await check(
    'NEG-CTRL (b): host denial, no reCAPTCHA anywhere → REJECTED',
    await checkForGoogleRejection(mockPage(['text=denied your request'])),
    true,
  );

  // 7. The detector no longer reads Meet's INVISIBLE scoring frame as a challenge:
  //    an ambiguous affordance next to it is not a solvable captcha, so the bot
  //    concludes instead of waiting for a solve that can never happen.
  await check(
    '#840 invisible scoring frame is NOT a challenge ("Try again" concludes, no stay-for-solve)',
    await checkForGoogleRejection(mockPage(['button:has-text("Try again")'], 'invisible')),
    true,
  );

  console.log('\n=== #840 — the stay-for-solve wager is BOUNDED ===');

  // 8. A live challenge suppresses the ambiguous indicator only within the grace
  //    window; past it the bot concludes terminal instead of polling forever.
  const boundedPage = mockPage(['button:has-text("Try again")'], 'live');
  const t0 = 1_000_000;
  await check(
    `bound: t+0s — live challenge suppresses (stay for solve)`,
    await checkForGoogleRejection(boundedPage, t0),
    false,
  );
  await check(
    `bound: t+${Math.round(GRACE_MS / 2000)}s (inside grace) — still staying for solve`,
    await checkForGoogleRejection(boundedPage, t0 + GRACE_MS / 2),
    false,
  );
  await check(
    `bound: t+${Math.round(GRACE_MS / 1000) + 1}s (past grace) — concludes TERMINAL, never loops forever`,
    await checkForGoogleRejection(boundedPage, t0 + GRACE_MS + 1_000),
    true,
  );

  // 8b. The clock is per-page and restarts after the page stops showing the
  //     indicator — a later, independent challenge gets its full grace.
  const freshPage = mockPage(['button:has-text("Try again")'], 'live');
  await check(
    'bound: a different page starts its own grace window (no shared clock)',
    await checkForGoogleRejection(freshPage, t0 + GRACE_MS * 10),
    false,
  );

  console.log('\n=== #840 — the SHIPPED wait concludes TERMINAL on the prod page shape ===');

  // 9. Altitude of the claim: not just the detector, the shipped
  //    waitForGoogleMeetingAdmission. The reported page — stale lobby text +
  //    "denied your request" + Meet's invisible reCAPTCHA frame — must throw the TYPED
  //    AdmissionError("denial"), which the JoinDriver maps to `rejected` →
  //    `awaiting_admission_rejected` (PERMANENT, no re-knock). Pre-fix it never threw:
  //    the poll looped to the 10-minute timeout, so the meeting sat `awaiting_admission`.
  //    The watchdog below is the "loops forever" detector — a verdict must arrive.
  {
    resetEscalation();
    const deniedPage = mockPage(
      ['text=Asking to be let in', 'text=denied your request'],
      'invisible',
    );
    const got = await outcomeOf(waitForGoogleMeetingAdmission(deniedPage, 20_000, {} as any));
    check(
      "#840 shipped waitForGoogleMeetingAdmission(denial + invisible captcha) → AdmissionError('denial')",
      got === "AdmissionError:denial",
      true,
      got,
    );
  }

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
    'This video call is being recorded and Gemini is taking notes',
    'Gemini is taking notes. A transcript is saved to the organizer\'s Drive',
    'This video call is being transcribed. The transcript will be shared with the host',
    'Your call audio and video will be shared with Read AI. RECORDING IS ON',
    'Gemini is taking notesRecording is on',   // adjacent blocks: textContent joins them with no space
  ];
  // Gemini's name alone does not make a recording notice one about notes.
  const GEMINI_RECORDS = 'This video call is being recorded for Gemini';
  for (const [text, config] of [
    [GEMINI, {}],
    [SHARED, {}],
    ...COMBINED.map((t) => [t, {}] as const),
    ...[TRANSCRIBED, RECORDED, GEMINI_RECORDS, ...COMBINED].map((t) => [t, { acceptRecordingNotice: true }] as const),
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
  for (const text of [TRANSCRIBED, RECORDED, GEMINI_RECORDS]) {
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
  // The recording notice holds even while another notice is up beside it.
  {
    const clicks: string[] = [];
    const page = mockPage([notice(GEMINI), notice(RECORDED)], false, ['John Doe'], undefined, clicks);
    await check('a notes notice beside a recording notice, no setting → held, no click',
      !(await checkForGoogleAdmissionIndicators(page)) && clicks.length === 0, true, JSON.stringify(clicks));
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

  console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
  process.exit(failed > 0 ? 1 : 0);
})();
