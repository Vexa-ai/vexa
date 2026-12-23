/**
 * Embedded Jitsi (JaaS, Brave Talk): the whole app lives in a cross-origin <iframe> and the page
 * around it has no jitsi DOM. Drives the shipped admission, password, removal and leave code over
 * stub frames, each with its own document and APP (no browser).
 *
 * Run: npx tsx src/jitsi/embedded.test.ts
 */
import { getAppJoinedState, isAdmitted, waitForJitsiMeetingAdmission } from "./admission";
import { fillPasswordPromptIfPresent } from "./password";
import { startJitsiRemovalMonitor } from "./removal";
import { leaveJitsiMeeting } from "./leave";
import { jitsiFrame, resolveConferenceFrame } from "./frame";

let passed = 0;
let failed = 0;
function check(name: string, ok: boolean, detail = "") {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ""}`); failed++; }
}

interface FrameState { dom?: string[]; text?: string; app?: any; broken?: boolean; password?: boolean; typed?: string[] }

function frameOf(state: FrameState): any {
  const has = (sel: string) => (state.dom ?? []).includes(sel);
  return {
    state,
    async evaluate(fn: any, arg?: any) {
      if (state.broken) throw new Error("frame was detached");
      const g = globalThis as any;
      const saved = { document: g.document, APP: g.APP };
      g.document = { body: { innerText: state.text ?? "" }, querySelector: (s: string) => has(s) ? { click() {} } : null, querySelectorAll: () => [] };
      g.APP = state.app;
      try { return await fn(arg); } finally { g.document = saved.document; g.APP = saved.APP; }
    },
    locator: (s: string) => {
      const l = {
        first: () => l,
        isVisible: async () => !state.broken && (has(s) || (!!state.password && s.includes('type="password"'))),
        fill: async (v: string) => { (state.typed ??= []).push(v); },
        press: async (k: string) => { (state.typed ??= []).push(k); },
      };
      return l;
    },
  };
}

/** A page whose top document is `top` and whose iframes are `children` (a live array). */
function pageOf(top: FrameState, children: any[]): any {
  const page = frameOf(top);
  return Object.assign(page, {
    mainFrame: () => page, frames: () => [page, ...children], url: () => "https://talk.example.com/Room",
    isClosed: () => false, on() {}, off() {}, async waitForTimeout() {}, async goto() {},
  });
}

const joinedApp = () => ({ conference: { isJoined: () => true } });

/** Run the removal monitor on a fast clock until it fires or `polls` polls have passed. */
async function removedWithin(page: any, polls: number, onPoll?: (n: number) => void): Promise<boolean> {
  const real = { setTimeout: globalThis.setTimeout, now: Date.now };
  let now = real.now(), n = 0, fired = false;
  Date.now = () => now;
  let next: (() => void) | null = null;
  (globalThis as any).setTimeout = (fn: () => void, ms: number) => { next = fn; now += ms; return 0; };
  try {
    const stop = startJitsiRemovalMonitor(page, () => { fired = true; });
    while (!fired && n < polls && next) {
      const run: () => void = next; next = null;
      n++;
      onPoll?.(n);
      run();
      for (let i = 0; i < 200 && !next && !fired; i++) await Promise.resolve();
    }
    stop();
  } finally { globalThis.setTimeout = real.setTimeout; Date.now = real.now; }
  return fired;
}

async function main() {
  console.log("\n=== which frame ===");
  const app = frameOf({ app: joinedApp() });
  const video = frameOf({ dom: ["audio, video"] });
  check("the app's frame, not another iframe with a video", (await resolveConferenceFrame(pageOf({}, [video, app]))) === app);
  check("a build without APP is found by its screens", (await jitsiFrame(pageOf({}, [video, frameOf({ dom: [".premeeting-screen"] })]))) !== video);
  check("no jitsi marks at all → the frame with media", (await resolveConferenceFrame(pageOf({}, [video]))) === video);
  const stock = pageOf({ app: joinedApp() }, [video]);
  check("a stock deployment → the page itself", (await resolveConferenceFrame(stock)) === stock);
  const empty = pageOf({}, []);
  check("nothing found → the page itself", (await resolveConferenceFrame(empty)) === empty);

  console.log("\n=== admission ===");
  check("joined in the iframe → admitted", await isAdmitted(pageOf({}, [app])));
  check("its verdict is read", (await getAppJoinedState(pageOf({}, [app]))) === "joined");
  check("no APP, stage in the iframe → admitted", await isAdmitted(pageOf({}, [frameOf({ dom: ["#largeVideoContainer"] })])));
  check("no APP, stage on the page → admitted", await isAdmitted(pageOf({ dom: ["#largeVideoContainer"] }, [])));
  check("no APP, prejoin still up → not admitted", !(await isAdmitted(pageOf({}, [frameOf({ dom: ["#largeVideoContainer", ".premeeting-screen"] })]))));
  check("no frame can be read → not admitted", !(await isAdmitted(pageOf({ broken: true }, [frameOf({ broken: true })]))));
  const declined = frameOf({ app: { conference: { isJoined: () => false } }, text: "Your request to join has been declined" });
  const err = await waitForJitsiMeetingAdmission(pageOf({}, [declined]), 5000, {} as any).then(() => null, (e: any) => e);
  check("a lobby decline in the iframe ends the wait", /rejected/.test(String(err?.message)), String(err?.message));

  console.log("\n=== room password ===");
  {
    const room = frameOf({ app: { conference: { isJoined: () => false } }, password: true });
    const widget = frameOf({ password: true });
    const page = pageOf({}, [widget, room]);
    check("the dialog in the iframe is filled and submitted",
      (await fillPasswordPromptIfPresent(page, { passcode: "s3cret" } as any)) === "submitted"
        && room.state.typed?.join() === "s3cret,Enter", JSON.stringify(room.state.typed));
    check("the password goes to no other iframe", !widget.state.typed && !page.state.typed);
  }
  {
    const page = pageOf({}, [frameOf({ app: joinedApp(), password: false }), frameOf({ password: true })]);
    check("a password field of another iframe is not the room's",
      (await fillPasswordPromptIfPresent(page, {} as any)) === "absent");
  }

  console.log("\n=== removal ===");
  const kicked = frameOf({ app: joinedApp() });
  check("the kick text in the iframe → removed", await removedWithin(pageOf({}, [kicked]), 12, (n) => { if (n === 8) kicked.state.text = "You have been kicked"; }));
  check("the same text in another iframe → still in", !(await removedWithin(pageOf({}, [app, frameOf({ text: "The conference has ended" })]), 12)));
  const children = [frameOf({ app: joinedApp() })];
  check("the iframe is taken off the page → removed", await removedWithin(pageOf({}, children), 14, (n) => { if (n === 8) children.length = 0; }));
  check("a live embedded conference → still in", !(await removedWithin(pageOf({}, [app]), 14)));

  console.log("\n=== leave ===");
  let hungUp = 0;
  await leaveJitsiMeeting(pageOf({}, [frameOf({ app: { conference: { hangup: async () => { hungUp++; } } } })]));
  check("the hangup goes to the app in the iframe", hungUp === 1);

  console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
  process.exit(failed > 0 ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
