/**
 * Embedded Jitsi (JaaS, Brave Talk): the whole app lives in a cross-origin <iframe> and the page
 * around it has no jitsi DOM. Drives the shipped admission, password, removal and leave code over
 * stub frames, each with its own document and APP (no browser).
 *
 * Run: npx tsx src/jitsi/tests/embedded.test.ts
 */
import "../../../../../scripts/test-clock.mjs";
import { getAppJoinedState, isAdmitted, waitForJitsiMeetingAdmission } from "../admission";
import { fillPasswordPromptIfPresent } from "../password";
import { startJitsiRemovalMonitor } from "../removal";
import { leaveJitsiMeeting } from "../leave";
import { addLandedHost, FRAME_ANSWER_MS, isMeetingFrame, jitsiFrame, resolveConferenceFrame, setMeetingHosts } from "../frame";

let passed = 0;
let failed = 0;
function check(name: string, ok: boolean, detail = "") {
  if (ok) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ""}`); failed++; }
}

interface FrameState { dom?: string[]; text?: string; app?: any; broken?: boolean; silent?: boolean; url?: string; password?: boolean; typed?: string[] }

function frameOf(state: FrameState): any {
  const has = (sel: string) => (state.dom ?? []).includes(sel);
  return {
    state,
    url: () => state.url ?? "https://widget.example.net/",
    async evaluate(fn: any, arg?: any) {
      if (state.silent) return new Promise(() => {});   // Playwright on a document that never loads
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
  // Only the monitor's own polls run on the fast clock; the wait for a silent frame stays real.
  (globalThis as any).setTimeout = (fn: () => void, ms: number) => {
    if (ms !== 3000) return real.setTimeout(fn, ms);
    next = fn; now += ms; return 0;
  };
  try {
    const stop = startJitsiRemovalMonitor(page, () => { fired = true; });
    while (!fired && n < polls && next) {
      const run: () => void = next; next = null;
      n++;
      onPoll?.(n);
      run();
      for (let i = 0; i < 200 && !next && !fired; i++) await Promise.resolve();
      while (!next && !fired) await new Promise((r) => setImmediate(r));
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
    const room = frameOf({ url: "https://8x8.vc/tenant/Room", app: { conference: { isJoined: () => false } }, password: true });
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

  {
    const waiting = () => ({ conference: { isJoined: () => false } });
    const enter = (page: any) => fillPasswordPromptIfPresent(page, { passcode: "s3cret" } as any);
    const stranger = frameOf({ app: waiting(), password: true });
    check("a frame of another host that shows the app and the dialog → the password is not entered",
      (await enter(pageOf({}, [stranger]))) === "absent" && !stranger.state.typed);
    const room = frameOf({ url: "https://8x8.vc/tenant/Room", app: waiting(), password: true });
    check("next to the real room → it goes to the room",
      (await enter(pageOf({}, [stranger, room]))) === "submitted" && !stranger.state.typed && room.state.typed?.length === 2);
    const own = frameOf({ url: "https://talk.example.com/embed/Room", app: waiting(), password: true });
    check("a frame on the meeting's own host → entered", (await enter(pageOf({}, [own]))) === "submitted");

    const hosted = (url: string) => frameOf({ url, app: waiting(), password: true });
    const listed = hosted("https://jitsi.corp.example/Room"), unlisted = hosted("https://jitsi.corp.example/Room");
    const withList = pageOf({}, [listed]), withoutList = pageOf({}, [unlisted]);
    setMeetingHosts(withList, "https://talk.example.com/Room", ["jitsi.corp.example", "10.20.0.0/16"]);
    setMeetingHosts(withoutList, "https://talk.example.com/Room");
    check("a host the operator listed → entered", (await enter(withList)) === "submitted");
    check("the same host, not listed → not entered", (await enter(withoutList)) === "absent" && !unlisted.state.typed);

    const page = pageOf({}, []);
    setMeetingHosts(page, "https://short.example.org/Room");
    check("the address a meeting URL redirected to is its own once landed",
      !isMeetingFrame(page, page) && (addLandedHost(page), isMeetingFrame(page, page)));
    const moved = pageOf({}, []);
    setMeetingHosts(moved, "https://short.example.org/Room");
    check("… also when the redirect comes only after the first look", (await enter(moved)) === "absent" && isMeetingFrame(moved, moved));
    for (const url of ["http://8x8.vc/Room", "https://8x8.vc.example.net/Room", "https://not8x8.vc/", "https://talk.example.com:8443/", "about:blank", "about:srcdoc", ""]) {
      check(`"${url}" is not the meeting's`, !isMeetingFrame(pageOf({}, []), frameOf({ url })));
    }
  }

  console.log("\n=== a frame that never answers ===");
  {
    const hung = () => frameOf({ silent: true, url: "about:blank" });
    const took = async (run: () => Promise<unknown>) => { const t = Date.now(); const r = await run(); return { r, ms: Date.now() - t }; };
    const slow = [hung(), hung(), hung()];

    let late = 0;   // the APP global appears on the third look
    const stockLate = pageOf({}, slow);
    stockLate.waitForTimeout = async () => { if (++late === 1) stockLate.state.app = joinedApp(); };
    const a = await took(() => waitForJitsiMeetingAdmission(stockLate, 20000, {} as any));
    check("admission: the app on the page appears late → admitted, waited for once", a.r === true && a.ms < FRAME_ANSWER_MS * 2, `${a.ms} ms`);
    const b = await took(() => isAdmitted(pageOf({ dom: ["#largeVideoContainer"] }, [hung(), hung()])));
    check("admission: a build without APP → admitted", b.r === true && b.ms < FRAME_ANSWER_MS * 2, `${b.ms} ms`);
    const c = await took(() => isAdmitted(pageOf({}, [hung(), frameOf({ url: "https://8x8.vc/t/Room", app: joinedApp() })])));
    check("admission: embedded behind it → admitted at once", c.r === true && c.ms < 500, `${c.ms} ms`);
    const d = await took(() => isAdmitted(pageOf({ app: joinedApp() }, [hung()])));
    check("admission: a stock deployment asks no other frame", d.r === true && d.ms < 100, `${d.ms} ms`);
    const lobby = await took(() => waitForJitsiMeetingAdmission(pageOf({}, [hung()]), 0, {} as any).catch((e: any) => e));
    check("admission: the waiting-room limit still ends the wait", (lobby.r as any)?.outcome === "lobby_timeout" && lobby.ms < FRAME_ANSWER_MS * 2, `${lobby.ms} ms`);

    let left = 0;
    const hangup = { conference: { isJoined: () => true, hangup: async () => { left++; } } };
    const e = await took(() => leaveJitsiMeeting(pageOf({}, [hung(), frameOf({ app: hangup })])));
    check("leave: hangs up in the embedded room behind it", left === 1 && e.ms < FRAME_ANSWER_MS * 2, `${e.ms} ms`);
    const f = await took(() => leaveJitsiMeeting(pageOf({ dom: [".hangup-button"] }, [hung(), hung()])));
    check("leave: a build without APP", f.r === true && f.ms < FRAME_ANSWER_MS * 2, `${f.ms} ms`);

    const back = pageOf({}, [frameOf({ app: joinedApp() })]);
    const room = back.frames()[1];
    await jitsiFrame(back);
    room.state.silent = true;
    check("the room stops answering → capture still goes to it", (await resolveConferenceFrame(back)) === room);
    const busy = frameOf({ app: joinedApp() });
    check("removal: a room that is there but does not answer is not gone",
      !(await removedWithin(pageOf({}, [busy]), 14, (n) => { if (n === 8) busy.state.silent = true; })));
    check("removal: the room goes while another frame hangs → removed",
      await (async () => { const kids = [hung(), frameOf({ app: joinedApp() })]; return removedWithin(pageOf({}, kids), 14, (n) => { if (n === 8) kids.length = 1; }); })());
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
