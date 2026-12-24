/**
 * #806 — Teams admission verdicts are TYPED (AdmissionError), not plain Errors.
 *
 * Teams had TWO layers of the same defect: (1) every denial/timeout threw a bare Error (the
 * denial message was byte-identical to the Google Meet path that throws a typed one), and
 * (2) even a typed throw would have been FLATTENED by the function's outer catch, which
 * re-wraps everything into `new Error("Bot was not admitted … ${message}")`. Either layer
 * alone turns a PERMANENT host denial into a transient `join_failure` the control plane
 * re-spawns 3× on the user's quota.
 *
 * Drives the SHIPPED waitForTeamsMeetingAdmission over a fabricated locator-only Page (the
 * Teams checks are all selector-visibility reads — same no-browser pattern as the jitsi and
 * zoom admission tests). Escalation note: cases conclude before any checkEscalation threshold
 * (see zoom/admission.test.ts) so the 5-minute escalation extension never latches.
 *
 * Run: npx tsx src/msteams/tests/admission.test.ts
 */

import { waitForTeamsMeetingAdmission } from "../admission";
import { teamsLobbyTextSelector } from "../selectors";
import { TEAMS_ANONYMOUS_JOIN_REFUSED, watchTeamsAnonymousRefusal } from "../anonymous-refusal";
import { AdmissionError } from "../../shared/admission";
import { resetEscalation } from "../../shared/escalation";
import { setHooks } from "../../_host";

let passed = 0;
let failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ""}`); failed++; }
}

/** A page whose world is a set of currently-visible selectors, mutable mid-test. */
function makePage(isVisible: (sel: string) => boolean): any {
  const locator = (sel: string): any => ({
    first: () => locator(sel),
    isVisible: async () => isVisible(sel),
    click: async () => {},
    count: async () => 0,
  });
  return {
    locator,
    getByRole: (_role: string, _opts?: any) => locator(`role:${_role}`),
    waitForTimeout: async (_ms: number) => {},
    evaluate: async (fn: any, arg?: any) => {
      (globalThis as any).document = { body: { innerText: "" } };
      try { return fn(arg); } finally { delete (globalThis as any).document; }
    },
  };
}

const LOBBY = "Someone will let you in shortly";
const LOBBY_BEFORE_START = "Someone will let you in when the meeting starts";
const DENIED = "Sorry, but you were denied";

/** Does Playwright's `text=` engine match `shown`? Quoted is the whole text, `/…/i` a pattern, bare a
 *  case-insensitive substring. Any other selector does not match. */
function textMatches(sel: string, shown: string): boolean {
  if (!sel.startsWith("text=")) return false;
  const body = sel.slice("text=".length);
  const pattern = body.match(/^\/(.*)\/([a-z]*)$/);
  if (pattern) return new RegExp(pattern[1], pattern[2]).test(shown);
  if (body.startsWith('"')) return body.slice(1, -1) === shown;
  return shown.toLowerCase().includes(body.toLowerCase());
}

async function outcomeOf(run: Promise<unknown>): Promise<string> {
  try { await run; return "resolved"; }
  catch (e: any) { return e instanceof AdmissionError ? `AdmissionError:${e.outcome}` : `Error:${e.message}`; }
}

async function main() {
  const cfg: any = {};

  console.log("\n=== host denial → typed PERMANENT denial (survives the outer catch) ===");
  {
    resetEscalation();
    // Start in the lobby; after a few polls the lobby disappears and the denial text renders —
    // the shipped flow then runs checkForTeamsRejection and must throw the TYPED verdict.
    let polls = 0;
    const page = makePage((sel) => {
      const denied = polls > 6;
      if (textMatches(sel, LOBBY)) { polls++; return !denied; }
      if (sel.includes(DENIED)) return denied;
      return false;
    });
    const got = await outcomeOf(waitForTeamsMeetingAdmission(page, 60_000, cfg));
    check("denial → AdmissionError('denial') — permanent, never re-spawned",
      got === "AdmissionError:denial", got);
  }

  console.log("\n=== Teams says the join failed → a join failure, not the host's refusal ===");
  for (const shown of ["Connection failed", "Unable to join", "Join failed"]) {
    resetEscalation();
    let polls = 0;
    const page = makePage((sel) => {
      const ended = polls > 6;
      if (textMatches(sel, LOBBY)) { polls++; return !ended; }
      return ended && textMatches(sel, shown);
    });
    const got = await outcomeOf(waitForTeamsMeetingAdmission(page, 60_000, cfg));
    check(`"${shown}" → AdmissionError('join_failure'), which may be tried again`, got === "AdmissionError:join_failure", got);
  }

  console.log("\n=== lobby forever → typed TRANSIENT lobby_timeout ===");
  {
    resetEscalation();
    // timeout=0: the admission poll loop is never entered; the final still-in-lobby check must
    // throw the typed timeout, not the old plain Error the outer catch then re-wrapped.
    const page = makePage((sel) => textMatches(sel, LOBBY));
    const got = await outcomeOf(waitForTeamsMeetingAdmission(page, 0, cfg));
    check("lobby timeout → AdmissionError('lobby_timeout') — the legit retry stays a retry",
      got === "AdmissionError:lobby_timeout", got);
  }

  console.log("\n=== the lobby is read from its text, before and after the meeting starts ===");
  for (const shown of [LOBBY, LOBBY_BEFORE_START, "Waiting for someone to let you in"]) {
    resetEscalation();
    // Only the text is on screen: no "Join now" button stands in for it.
    const got = await outcomeOf(waitForTeamsMeetingAdmission(makePage((sel) => textMatches(sel, shown)), 0, cfg));
    check(`"${shown}" is the lobby`, got === "AdmissionError:lobby_timeout", got);
  }
  for (const shown of ["Type your name", "You let someone in", "Let guests in"]) {
    check(`"${shown}" is not the lobby`, !textMatches(teamsLobbyTextSelector, shown));
  }

  console.log("\n=== an UNTYPED failure still reads as a plain Error (no over-typing) ===");
  {
    resetEscalation();
    // Nothing visible at all: no lobby, no denial, no admission indicators. That is genuinely
    // indeterminate — it must NOT be dressed up as a typed admission verdict.
    const page = makePage(() => false);
    const got = await outcomeOf(waitForTeamsMeetingAdmission(page, 0, cfg));
    check("indeterminate state stays a plain Error (transient join_failure at the driver)",
      got.startsWith("Error:"), got);
  }

  console.log("\n=== the lobby goes away and nothing shows the bot in: it is not taken as admitted ===");
  {
    resetEscalation();
    const states: string[] = [];
    let helpAsked = false;
    setHooks({ onState: (state) => { states.push(state); if (state === "needs_human_help") helpAsked = true; } });
    let lobbyReads = 0;
    // The lobby text shows for the first reads, then the page shows neither the lobby, a denial nor a Leave
    // button. Once help is asked, the host refuses, which ends the wait.
    const page = makePage((sel) => {
      if (textMatches(sel, LOBBY)) return ++lobbyReads <= 3;
      if (sel.includes(DENIED)) return helpAsked;
      return false;
    });
    const got = await outcomeOf(waitForTeamsMeetingAdmission(page, 60_000, cfg));
    setHooks({});
    check("a page with no admission sign is not admitted", got !== "resolved", got);
    check("the bot asks for help while it cannot tell", states.includes("needs_human_help"), states.join(","));
  }

  console.log("\n=== the lobby goes away and nothing ever shows: the join fails within a transition's time ===");
  {
    resetEscalation();
    setHooks({ onState: () => {} });
    let lobbyReads = 0, reads = 0;
    // A lobby budget of 10 min; the page shows neither the lobby, a denial nor a Leave button after the first reads.
    const page = makePage((sel) => { reads++; return textMatches(sel, LOBBY) && ++lobbyReads <= 3; });
    let waits = 0;
    page.waitForTimeout = async () => { waits++; };
    const got = await outcomeOf(waitForTeamsMeetingAdmission(page, 600_000, cfg));
    setHooks({});
    // 2 s a read (admissionPollMs) for 30 s (transitionTimeoutMs): about 15 polls, not the 300 of the lobby budget.
    check("it fails the join as a plain failure that names the missing indicators",
      got.startsWith("Error:") && got.includes("no meeting indicators found"), got);
    check("within a transition's time, not the lobby's budget", waits <= 40, `${waits} waits`);
  }

  console.log("\n=== Teams refuses an anonymous guest: only the page console says so ===");
  const REFUSED = "Failed to get observable call. error=Create/Join conversation failed because Anonymous Join is disabled. ccCode: 403, ccSubCode: 5761, resultCategory: ExpectedError";
  // Where the refusal arrives: before the wait, in the lobby wait, while polling, in the late lobby wait.
  const stages: Array<[string, (sel: string, reads: number) => boolean, number]> = [
    ["before the wait", (sel) => sel.includes("Join now"), 0],
    ["in the lobby wait", (sel) => sel.includes("Join now"), 20],
    ["while polling", () => false, 40],
    ["in the late lobby wait", (sel, reads) => reads > 40 && sel.includes(LOBBY), 60],
  ];
  for (const [stage, visible, at] of stages) {
    resetEscalation();
    let say: (msg: any) => void = () => {};
    let reads = 0;
    const page = makePage((sel) => {
      if (++reads === at) say({ text: () => REFUSED });
      return visible(sel, reads);
    });
    page.on = (event: string, fn: any) => { if (event === "console") say = fn; };
    watchTeamsAnonymousRefusal(page);
    say({ text: () => "waitForCallRegion failed with error: Call disconnected, ccSubCode: 57610" });
    if (at === 0) say({ text: () => REFUSED });
    let error: any = null;
    // Unfixed, the lobby waits spin on their whole budget: 2 s is enough to tell the two apart.
    try { await waitForTeamsMeetingAdmission(page, 2_000, cfg); } catch (e) { error = e; }
    check(`refused ${stage} → a typed denial that names it, at once`,
      error instanceof AdmissionError && error.outcome === "denial" && error.message.startsWith(`${TEAMS_ANONYMOUS_JOIN_REFUSED}: `)
        && reads >= at && reads < at + 200, `${error?.message} after ${reads} reads`);
  }

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
