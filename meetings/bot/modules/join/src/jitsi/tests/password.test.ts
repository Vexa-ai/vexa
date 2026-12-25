/**
 * Late-arriving room-password dialog (TAKE finding on #543): the prompt is
 * delivered over the XMPP round-trip and can land AFTER join.ts's early check,
 * during the admission wait. These tests drive the SHIPPED
 * `fillPasswordPromptIfPresent` + `waitForJitsiMeetingAdmission` over a
 * fabricated Page stub (same pattern as the other jitsi tests: no browser).
 *
 * Run: npx tsx src/jitsi/tests/password.test.ts
 */

import { fillPasswordPromptIfPresent } from "../password";
import { waitForJitsiMeetingAdmission } from "../admission";
import { AdmissionError } from "../../shared/admission";
import { resetEscalation } from "../../shared/escalation";
import { setJoinPolicy } from "../../_host";

let passed = 0;
let failed = 0;

function check(name: string, ok: boolean, detail?: string) {
  if (ok) {
    console.log(`  \x1b[32mPASS\x1b[0m  ${name}`);
    passed++;
  } else {
    console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ""}`);
    failed++;
  }
}

/**
 * A fabricated Playwright Page. Controls:
 *  - `dialogVisibleAfterPolls`: the password dialog becomes visible only after
 *    N waitForTimeout ticks (simulating the XMPP-delayed prompt).
 *  - filling + Enter marks the room joined (APP.conference.isJoined → true) and
 *    hides the dialog — the real deployment behavior on a correct passcode.
 *  - `roomPassword`: when set, only that passcode opens the room; any other leaves the dialog up.
 */
function makePageStub(opts: { dialogVisibleAfterPolls: number; roomPassword?: string }) {
  const state = {
    ticks: 0,
    filled: [] as string[],
    enters: 0,
    joined: false,
    dialogUp: () => !state.joined && state.ticks >= opts.dialogVisibleAfterPolls,
  };
  const pwLocator = {
    first() { return this; },
    async isVisible(_o?: any) { return state.dialogUp(); },
    async fill(v: string) { state.filled.push(v); },
    async press(key: string) {
      if (key === "Enter" && state.filled.length > 0) {
        state.enters++;
        // correct passcode → conference goes live
        state.joined = opts.roomPassword === undefined || state.filled[state.filled.length - 1] === opts.roomPassword;
      }
    },
    async waitFor(_o?: any) { if (!state.dialogUp()) throw new Error("timeout"); },
  };
  const hiddenLocator = {
    first() { return this; },
    async isVisible(_o?: any) { return false; },
    async waitFor(_o?: any) { throw new Error("timeout"); },
  };
  const page: any = {
    url: () => "https://meet.example.org/Room",
    locator(sel: string) {
      return sel.includes('type="password"') ? pwLocator : hiddenLocator;
    },
    async waitForTimeout(_ms: number) { state.ticks++; },
    // evaluate runs the probe fn in-node; getAppJoinedState reads globalThis.APP.
    async evaluate(fn: any, arg?: any) { return fn(arg); },
  };
  return { page, state };
}

async function main() {
  console.log("\n=== fillPasswordPromptIfPresent — idempotent instant check ===");

  {
    const { page, state } = makePageStub({ dialogVisibleAfterPolls: 2 });
    (globalThis as any).APP = { conference: { isJoined: () => state.joined } };
    const cfg: any = { passcode: "s3cret" };

    check("dialog absent → 'absent', nothing filled",
      (await fillPasswordPromptIfPresent(page, cfg)) === "absent" && state.filled.length === 0);

    state.ticks = 2; // dialog now up
    check("dialog present → fills passcode and submits",
      (await fillPasswordPromptIfPresent(page, cfg)) === "submitted"
        && state.filled.join(",") === "s3cret" && state.enters === 1);

    state.joined = false; state.ticks = 3; // dialog visible again (wrong-password shape)
    check("second call does NOT resubmit (idempotent per page)",
      (await fillPasswordPromptIfPresent(page, cfg)) === "already-submitted"
        && state.filled.length === 1);
  }

  {
    const { page, state } = makePageStub({ dialogVisibleAfterPolls: 0 });
    (globalThis as any).APP = { conference: { isJoined: () => state.joined } };
    let threw: any;
    try { await fillPasswordPromptIfPresent(page, { passcode: "" } as any); }
    catch (e: any) { threw = e; }
    check("dialog present without passcode → a passcode_required denial, as on Zoom, not a retried failure",
      threw instanceof AdmissionError && threw.outcome === "denial" && String(threw.message).includes("passcode_required"),
      `${threw?.outcome ?? ""} ${threw?.message ?? threw}`);
  }

  console.log("\n=== waitForJitsiMeetingAdmission — late dialog answered in the poll loop ===");

  {
    // Dialog appears only after a few poll ticks — i.e. AFTER join.ts's early
    // window. Pre-fix, the loop never touched it and the bot sat to timeout.
    const { page, state } = makePageStub({ dialogVisibleAfterPolls: 4 });
    (globalThis as any).APP = { conference: { isJoined: () => state.joined } };
    const cfg: any = { passcode: "room-pass" };

    let admitted = false; let err = "";
    try { admitted = await waitForJitsiMeetingAdmission(page, 30000, cfg); }
    catch (e: any) { err = String(e.message); }

    check("admission loop fills the late-appearing password dialog and admits",
      admitted === true && state.filled.join(",") === "room-pass" && state.enters === 1,
      err || `filled=${JSON.stringify(state.filled)}`);
  }

  {
    // Late dialog + NO passcode → the loop fails fast with the structured
    // reason instead of waiting out the full admission timeout.
    const { page, state } = makePageStub({ dialogVisibleAfterPolls: 3 });
    (globalThis as any).APP = { conference: { isJoined: () => state.joined } };
    let err = "";
    try { await waitForJitsiMeetingAdmission(page, 30000, { passcode: "" } as any); }
    catch (e: any) { err = String(e.message); }
    check("late dialog without passcode → fail fast with passcode_required",
      err.includes("passcode_required"));
  }

  {
    // A wrong passcode: the dialog stays up after the submit. The bot ends the join as a refusal,
    // which is not tried again, instead of waiting out the lobby budget.
    const realNow = Date.now;
    let now = 1_000_000;
    Date.now = () => now;
    resetEscalation();
    const { page, state } = makePageStub({ dialogVisibleAfterPolls: 0, roomPassword: "right" });
    page.waitForTimeout = async (ms: number) => { state.ticks++; now += ms; };
    (globalThis as any).APP = { conference: { isJoined: () => state.joined } };
    const started = now;
    let err: any;
    try { await waitForJitsiMeetingAdmission(page, 600_000, { passcode: "wrong" } as any); }
    catch (e) { err = e; }
    Date.now = realNow;
    check("wrong passcode → submitted once, then a password_wrong denial well inside the lobby budget",
      err instanceof AdmissionError && err.outcome === "denial" && String(err.message).includes("password_wrong")
        && state.enters === 1 && now - started < 30_000,
      `${err?.outcome ?? ""} ${err?.message ?? err} after ${now - started}ms, enters=${state.enters}`);
  }

  {
    // A prompt window set short to join faster does not shorten the room's time to take a right passcode: a
    // refusal is final, so the dialog must stay up at least five seconds after the submit to count as wrong.
    const realNow = Date.now;
    let now = 2_000_000;
    Date.now = () => now;
    setJoinPolicy({ jitsi: { passwordPromptTimeoutMs: 2000 } });
    const { page, state } = makePageStub({ dialogVisibleAfterPolls: 0, roomPassword: "right" });
    (globalThis as any).APP = { conference: { isJoined: () => state.joined } };
    const cfg: any = { passcode: "slow-room" };
    const first = await fillPasswordPromptIfPresent(page, cfg);
    now += 3000;
    const slow = await fillPasswordPromptIfPresent(page, cfg);
    now += 2000;
    const late = await fillPasswordPromptIfPresent(page, cfg);
    Date.now = realNow;
    setJoinPolicy({});
    check("a short prompt window still gives the room five seconds before the passcode counts as wrong",
      first === "submitted" && slow === "already-submitted" && late === "wrong", `${first} ${slow} ${late}`);
  }

  delete (globalThis as any).APP;
  console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
  process.exit(failed > 0 ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
