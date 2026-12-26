/**
 * Whose "no" is on the page: the host's, an error page's, or a captcha nobody solved.
 *
 * A normal waiting screen ("Return to home screen") is no denial. Explicit denial text wins over any
 * captcha, since Meet loads an invisible scoring frame on every join; only a visible, challenge-sized
 * widget counts as a captcha, and the wait for someone to solve it ends (join_policy captchaSolveMs).
 * Generic error buttons ("Try again") are still reported as a denial.
 */
import { checkForGoogleRejection } from "../rejection";
import { DEFAULT_JOIN_POLICY } from "../../policy";
import { checkForWaitingRoomIndicators } from "../admission-signals";
import { resetEscalation } from "../../shared/escalation";
import { waitForGoogleMeetingAdmission } from "../admission";
import { check, mockPage, outcomeOf, finish } from "./admission-page";
const GRACE_MS: number = DEFAULT_JOIN_POLICY.google_meet.captchaSolveMs;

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

  // 2b. The error page's reason says what the page showed, and does not name the host.
  {
    resetEscalation();
    let message = '';
    try { await waitForGoogleMeetingAdmission(mockPage(['button:has-text("Try again")']), 20_000, {} as any); }
    catch (e: any) { message = String(e?.message); }
    await check(
      'error page ("Try again") → its reason names a Meet error page, not the meeting admin',
      message.startsWith('google_meet_error_page:') && !/admin/i.test(message),
      true,
      message,
    );
  }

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

  finish();
})();
