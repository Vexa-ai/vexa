/**
 * #806 — Zoom admission verdicts are TYPED (AdmissionError), not plain Errors.
 *
 * Every Zoom admission failure used to throw a bare Error, so the driver's `instanceof
 * AdmissionError` check missed it and the orchestrator blanket-mapped it to a TRANSIENT
 * `join_failure` — the retry classifier then RE-SPAWNED bots against meetings that had
 * DENIED them (a host rejection re-knocked 3×; the RTMS anti-bot wall was retried into
 * the same wall), burning user quota on permanent verdicts.
 *
 * Drives the SHIPPED waitForZoomMeetingAdmission over a fabricated Page whose `evaluate`
 * runs the probe fns in-node against a fake `document` (same no-browser pattern as
 * jitsi/admission.test.ts).
 *
 * Run: npx tsx src/zoom/tests/admission.test.ts
 */

import { waitForZoomMeetingAdmission, checkForZoomAdmissionSilent, ZOOM_BOT_WALL_MESSAGE } from "../admission";
import { zoomMeetingAppSelector } from "../selectors";
import { AdmissionError } from "../../shared/admission";
import { zoomNameInputSelector, zoomJoinButtonSelector } from "../selectors";
import { setHooks } from "../../_host";
import { resetEscalation } from "../../shared/escalation";

let passed = 0;
let failed = 0;
function check(name: string, ok: boolean, detail?: string) {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ""}`); failed++; }
}

/**
 * A page whose DOM is body text plus a declared set of present selectors.
 *
 * `locator().isVisible()` always returns false — which is not a limitation but
 * the single most important property of this harness: it reproduces Zoom's
 * auto-hidden footer toolbar, the state in which every visibility probe lies
 * about a bot that is genuinely in the meeting.
 *
 * `present` lists selectors for which `document.querySelector` returns an
 * element. Exact-string matching is enough here because showsMeeting() queries
 * the selector constants verbatim.
 *
 * The probe is rebuilt from its source, as a browser does, so one that leans on a name from this
 * module or from the loader throws here too.
 */
function makePage(bodyText: () => string, present: string[] = []): any {
  const locator = (sel: string): any => ({
    first: () => locator(sel),
    isVisible: async () => false,
    click: async () => {},
    count: async () => 0,
  });
  return {
    evaluate: async (fn: any, arg?: any) => {
      (globalThis as any).document = {
        body: { innerText: bodyText() },
        querySelector: (sel: string) => (present.includes(sel) ? ({} as any) : null),
        querySelectorAll: (sel: string) => (present.includes(sel) ? [{} as any] : []),
      };
      try { return new Function(`return (${fn.toString()})`)()(arg); } finally { delete (globalThis as any).document; }
    },
    locator,
    waitForTimeout: async (_ms: number) => {},
  };
}

async function outcomeOf(run: Promise<unknown>): Promise<string> {
  try { await run; return "resolved"; }
  catch (e: any) { return e instanceof AdmissionError ? `AdmissionError:${e.outcome}` : `Error:${e.message}`; }
}

async function main() {
  const cfg: any = {};

  // NB on escalation: once checkEscalation fires (elapsed > 80% of timeout, or >10s of unknown
  // state), the module latches a 5-MINUTE timeout extension — with a no-op waitForTimeout that
  // turns the poll into a minutes-long busy spin. Each case below is shaped to conclude before
  // any escalation threshold: the timeout case uses timeoutMs=0 (the poll loop is never entered),
  // and the rejection flips on the second iteration (~4s of logical unknown time, under the 10s
  // bar). resetEscalation() between cases keeps the latch from leaking across them.

  console.log("\n=== admission never granted → typed TRANSIENT lobby_timeout ===");
  {
    resetEscalation();
    const page = makePage(() => "");
    const got = await outcomeOf(waitForZoomMeetingAdmission(page, 0, cfg));
    check("timeout → AdmissionError('lobby_timeout') — the legit retry case stays a retry",
      got === "AdmissionError:lobby_timeout", got);
  }

  console.log("\n=== RTMS anti-bot wall (pre-poll) → typed PERMANENT denial ===");
  {
    resetEscalation();
    const page = makePage(() => "Automated bots aren't allowed. This meeting must use Zoom RTMS.");
    const got = await outcomeOf(waitForZoomMeetingAdmission(page, 4000, cfg));
    check("anti-bot wall → AdmissionError('denial'), never a retried join_failure",
      got === "AdmissionError:denial", got);
  }

  console.log("\n=== the wall and a sign-in page are told apart, and neither asks for help ===");
  {
    const states: string[] = [];
    setHooks({ onState: (state) => { states.push(state); } });
    const WALL = "We detected you may be a bot. Automated bots aren\u2019t allowed to join this meeting. Sign in to join";
    const run = async (text: () => string, bot: any = cfg) => {
      resetEscalation(); states.length = 0;
      try { await waitForZoomMeetingAdmission(makePage(text), 8_000, bot); return null; } catch (e: any) { return e; }
    };
    const wall = await run(() => WALL);
    check("the wall is Zoom's refusal, though it offers to sign in", wall?.outcome === "denial" && wall?.message === ZOOM_BOT_WALL_MESSAGE, String(wall));
    check("its message names no way in that Vexa does not have", !/route to|RTMS path/i.test(ZOOM_BOT_WALL_MESSAGE));
    check("a run that ends at once is not reported as needing help", !states.includes("blocked"), states.join());
    const signIn = await run(() => "Sign in to join this meeting");
    check("only \"sign in to join\" → the meeting admits signed-in users", signIn?.outcome === "auth_session_missing" && /auth_required/.test(signIn?.message), String(signIn));
    const broken = await run(() => "Automated bots\naren't allowed to join this meeting");
    check("the wall is read across a line break", broken?.outcome === "denial", String(broken));
    let reads = 0;
    const late = await run(() => (reads++ < 9 ? "Sign in to join" : WALL));
    check("the wall's text coming in after its sign-in button is still the wall", late?.outcome === "denial", String(late));
    reads = 0;
    const signedIn = await run(() => (reads++ < 60 ? "Sign in to join" : WALL), { authenticated: true });
    check("a signed-in bot is not ended by a sign-in page alone, only by the wall after it", signedIn?.outcome === "denial", String(signedIn));
    setHooks({});
  }

  console.log("\n=== host rejection during the poll → typed PERMANENT denial ===");
  {
    resetEscalation();
    // First evaluate calls see a neutral page (no wall, not admitted), then the removal text lands.
    let polled = 0;
    const page = makePage(() => (polled++ < 3 ? "" : "You have been removed from the meeting"));
    const got = await outcomeOf(waitForZoomMeetingAdmission(page, 30_000, cfg));
    check("host rejection → AdmissionError('denial') — a re-knock cannot succeed",
      got === "AdmissionError:denial", got);
  }

  // ── the waiting room is recognised however Zoom formats its sentence ──
  // Zoom renders "Host has joined. We've let them know you're here." with a typographic apostrophe, in separate elements
  // (so a line break lands between the sentences), and inside the same `.meeting-app` shell as a real meeting. An exact
  // substring match missed it, the shell fallback read "admitted", and the bot reported itself in the meeting while it sat
  // in the host's waiting room (seen live, 2026-10-02). The shell is visible and the Leave button is not, as there.
  function pageWithShell(bodyText: string): any {
    const page = makePage(() => bodyText);
    const plain = page.locator;
    page.locator = (sel: string): any => {
      const l = plain(sel);
      l.isVisible = async () => sel === zoomMeetingAppSelector;
      l.first = () => l;
      return l;
    };
    return page;
  }
  {
    const cases: [string, string][] = [
      ["a curly apostrophe", "Host has joined. We\u2019ve let them know you\u2019re here."],
      ["a line break between the sentences", "Host has joined.\nWe've let them know you're here."],
      ["both, with extra spacing", "  Host has joined.\n\n  We\u2019ve   let them know you\u2019re here.  "],
      ["different capitalisation", "HOST HAS JOINED. WE'VE LET THEM KNOW YOU'RE HERE."],
    ];
    for (const [what, text] of cases) {
      const admitted = await checkForZoomAdmissionSilent(pageWithShell(text));
      check(`waiting room with ${what} is not read as admitted`, admitted === false, `admitted=${admitted}`);
    }
    const inMeeting = await checkForZoomAdmissionSilent(pageWithShell("Robin Example  Vexa  Participants  Chat  Share Screen"));
    check("a meeting shell with no waiting-room text is still admitted", inMeeting === true, `admitted=${inMeeting}`);
  }

  // ---- checkForZoomAdmissionSilent: the post-ACTIVE verification ------------
  //
  // Its caller leaves the meeting when this returns false, so a wrong `false`
  // costs the whole recording. All three cases run with every locator invisible
  // (auto-hidden footer) — the state that made the old ordering fail.

  console.log("\n=== admitted, footer auto-hidden, generic lobby substring on screen ===");
  {
    // The regression. Bot IS in the meeting: a footer control is in the DOM. The
    // toolbar has auto-hidden so isVisible() is false everywhere, and an
    // in-meeting toast contains 'Please wait' — a zoomWaitingRoomTexts entry.
    // Old ordering: text probe ran first, returned false, caller left the call.
    const page = makePage(
      () => "Please wait while we connect your audio",
      ["#wc-footer", ".meeting-app"],
    );
    const got = await checkForZoomAdmissionSilent(page);
    check("footer marker present outranks a generic lobby substring — bot stays in the meeting",
      got === true, `got ${got}`);
  }

  console.log("\n=== genuinely in the waiting room → still not admitted ===");
  {
    // No footer controls exist in the lobby. `.meeting-app` IS present, because
    // Zoom renders the waiting room inside it — so the lobby text must still
    // veto the weak fallback (meeting_id=36, 2026-04-26).
    const page = makePage(
      () => "Host has joined. We've let them know you're here",
      [".meeting-app"],
    );
    const got = await checkForZoomAdmissionSilent(page);
    check("lobby copy + .meeting-app but no footer → NOT admitted (no regression of #36)",
      got === false, `got ${got}`);
  }

  console.log("\n=== pre-join form on screen → never admitted ===");
  {
    // Pre-join is the one case that outranks footer evidence (meeting_id=31).
    const page = makePage(
      () => "Enter Meeting Info",
      ["#wc-footer", zoomNameInputSelector],
    );
    const got = await checkForZoomAdmissionSilent(page);
    check("pre-join form vetoes footer markers → NOT admitted (no regression of #31)",
      got === false, `got ${got}`);
  }

  console.log("\n=== footer controls present, but the page is something else → not admitted ===");
  {
    const footer = ["#wc-footer", ".meeting-app"];
    const cases: Array<[string, string, string[]]> = [
      ["classic client name field", "Your Name", [zoomNameInputSelector]],
      ["classic client Join button", "Join", [zoomJoinButtonSelector]],
      ["passcode screen known only by its text", "Enter Meeting Info", []],
      ["waiting-room sentence", "Please wait, the meeting host will let you in soon.", []],
    ];
    for (const [name, text, extra] of cases) {
      const got = await checkForZoomAdmissionSilent(makePage(() => text, [...footer, ...extra]));
      check(`${name} → NOT admitted`, got === false, `got ${got}`);
    }
  }

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
