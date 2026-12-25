/**
 * The chat against a fake app state: earlier messages are marked as such, a new one is emitted once even when the
 * app replaces its list, the bot's own never; and a message sent goes through the conference's own call.
 */
import "../../../../../scripts/test-clock.mjs";
import {
  createJitsiChat, postJitsiChatMessage, sendJitsiChatMessage,
  jitsiChatContainerSelectors, jitsiChatMessageSelectors,
  jitsiChatSenderSelectors, jitsiChatTextSelectors,
  type JitsiChatMessage,
} from "../index.js";
import { fakeState, sent, sleep } from "../../tests/fake-app.js";

let failed = 0;
const check = (name: string, cond: boolean, detail = "") => {
  console.log(`  ${cond ? "✅" : "❌"} ${name}${cond ? "" : "  — " + detail}`);
  if (!cond) failed++;
};

async function main() {
  // ── chat: history goes out marked, with its time; new messages emit once ─────
  fakeState["features/chat"].messages = [
    { id: "m1", displayName: "Alice", message: "hello from before the bot joined", messageType: "remote", timestamp: 1 },
    { id: "m0", displayName: "Alice", message: "nobody knows when", messageType: "remote" },
  ];
  const got: JitsiChatMessage[] = [], looks: number[] = [];
  const lines: string[] = [];
  const chat = createJitsiChat({
    pollMs: 10, onMessage: (m) => got.push(m), onFirstLook: (n) => looks.push(n), log: (l) => lines.push(l),
  });
  await sleep(40);
  check("history with a time is marked as standing, and one without is not emitted",
    got.length === 1 && got[0].standing === true && got[0].at === 1, JSON.stringify(got));
  check("the first look says how many lines there were, once", looks.join() === "2");
  got.length = 0;

  fakeState["features/chat"].messages = [
    ...fakeState["features/chat"].messages,
    { id: "m2", displayName: "Bob", message: "agenda is in the doc", messageType: "remote", timestamp: 2 },
    { id: "m3", displayName: "", message: "anonymous ping", messageType: "remote", timestamp: 3 },
    { id: "m4", displayName: "Eve", message: "boom", messageType: "error", timestamp: 4 },
    { id: "m5", displayName: "Vexa", message: "sent by the bot itself", messageType: "local", timestamp: 5 },
  ];
  await sleep(40);
  check("new message emitted", got.some((m) => m.sender === "Bob" && m.text === "agenda is in the doc"), JSON.stringify(got));
  check("with its time, and not as standing", got[0].at === 2 && got[0].standing === undefined, JSON.stringify(got));
  check("the log tells of the line, not who or what",
    lines.length > 0 && !lines.some((l) => l.includes("Bob") || l.includes("agenda")), JSON.stringify(lines));
  check("missing displayName → Unknown", got.some((m) => m.sender === "Unknown" && m.text === "anonymous ping"), JSON.stringify(got));
  check("error-type messages filtered", !got.some((m) => m.text === "boom"), JSON.stringify(got));
  check("the bot's own (local) messages never echo back", !got.some((m) => m.text === "sent by the bot itself"), JSON.stringify(got));

  const before = got.length;
  await sleep(30);
  check("no duplicate emissions on re-poll", got.length === before, `${got.length} vs ${before}`);

  // ── store replacement (reconnect / p2p↔JVB move / history cap): the array shrinks to a
  // retained tail — already-delivered messages must NOT re-emit, and new ones still do. ──
  fakeState["features/chat"].messages = [
    { id: "m2", displayName: "Bob", message: "agenda is in the doc", messageType: "remote", timestamp: 2 },
    { id: "m5", displayName: "Vexa", message: "sent by the bot itself", messageType: "local", timestamp: 5 },
  ];
  await sleep(30);
  check("store replacement re-emits nothing", got.length === before, `${got.length} vs ${before}`);
  fakeState["features/chat"].messages = [
    ...fakeState["features/chat"].messages,
    { id: "m6", displayName: "Carol", message: "fresh after the resync", messageType: "remote", timestamp: 6 },
  ];
  await sleep(30);
  check(
    "post-resync message emits once",
    got.filter((m) => m.text === "fresh after the resync").length === 1,
    JSON.stringify(got),
  );

  check("chat mode = redux", chat.getState().mode === "redux", chat.getState().mode ?? "null");
  chat.destroy();

  // ── send path ────────────────────────────────────────────────────────────────
  // ── a sent line counts only once the conference shows it ─────────────────────
  const room = (globalThis as any).APP.conference._room;
  const plainSend = room.sendTextMessage;
  const answer = (messageType: string) => {
    room.sendTextMessage = (t: string) => setTimeout(() => {
      fakeState["features/chat"].messages = [
        ...fakeState["features/chat"].messages, { id: `a${Math.random()}`, displayName: "Vexa", message: t, messageType, timestamp: 9 },
      ];
    }, 5);
  };
  answer("local");
  check("posted once the bot's own line shows", await postJitsiChatMessage("notice", 500) === "shown");
  answer("error");
  check("a line the server refuses is not posted", await postJitsiChatMessage("notice", 500) === "not_landed");
  let sends = 0;
  room.sendTextMessage = (t: string) => {
    sends++;
    setTimeout(() => {
      fakeState["features/chat"].messages = [...fakeState["features/chat"].messages,
        { id: `e${Math.random()}`, message: "another line was refused", messageType: "error", timestamp: 9 }];
    }, 5);
    setTimeout(() => {
      fakeState["features/chat"].messages = [...fakeState["features/chat"].messages,
        { id: `a${Math.random()}`, displayName: "Vexa", message: t, messageType: "local", timestamp: 9 }];
    }, 400);
  };
  check("an error about another line does not make the bot's own line a failure",
    await postJitsiChatMessage("notice", 2000) === "shown" && sends === 1, `sends=${sends}`);
  room.sendTextMessage = () => {};
  check("a line that never shows is not posted, whatever an earlier one did", await postJitsiChatMessage("notice", 30) === "not_landed");
  room.sendTextMessage = plainSend;
  sent.length = 0;

  check("sendJitsiChatMessage uses the conference API", sendJitsiChatMessage("hi room") === true && sent[0] === "hi room", JSON.stringify(sent));
  delete (globalThis as any).APP.conference;
  check("send returns false when the API is absent", sendJitsiChatMessage("nope") === false);

  // ── the page, when the app's state is not there ──
  {
    const el = (selectors: Record<string, any>) => ({ querySelector: (s: string) => selectors[s] ?? null });
    const line = (sender: string, text: string) => el({ [jitsiChatSenderSelectors[0]]: { textContent: sender }, [jitsiChatTextSelectors[0]]: { textContent: text } });
    const lines = [line("Ada", "stop")];
    const app = (globalThis as any).APP, before = (globalThis as any).document;
    (globalThis as any).APP = undefined;
    (globalThis as any).document = el({ [jitsiChatContainerSelectors[0]]: { querySelectorAll: (s: string) => (s === jitsiChatMessageSelectors[0] ? lines : []) } });
    const read: JitsiChatMessage[] = [];
    const fallback = createJitsiChat({ pollMs: 10, settleMs: 25, onMessage: (m) => read.push(m) });
    check("page: a line there at the first look is standing", read.length === 1 && read[0].standing === true && read[0].at === undefined, JSON.stringify(read));
    await sleep(40);
    lines.push(line("Ada", "stop"));
    await sleep(40);
    check("page: the same words by the same person again are a new line, once", read.length === 2 && !read[1].standing, JSON.stringify(read));
    fallback.destroy();
    (globalThis as any).APP = app;
    (globalThis as any).document = before;
  }

  // ── the page, while its list is still drawn at the first look ──
  {
    const el = (selectors: Record<string, any>) => ({ querySelector: (s: string) => selectors[s] ?? null });
    const line = (sender: string, text: string) => el({ [jitsiChatSenderSelectors[0]]: { textContent: sender }, [jitsiChatTextSelectors[0]]: { textContent: text } });
    const lines: any[] = [];
    const app = (globalThis as any).APP, before = (globalThis as any).document;
    (globalThis as any).APP = undefined;
    (globalThis as any).document = el({ [jitsiChatContainerSelectors[0]]: { querySelectorAll: (s: string) => (s === jitsiChatMessageSelectors[0] ? lines : []) } });
    const read: JitsiChatMessage[] = [];
    const fallback = createJitsiChat({ pollMs: 10, settleMs: 25, onMessage: (m) => read.push(m) });
    lines.push(line("Ada", "stop"));
    await sleep(100);
    check("page: a line drawn just after the first look is standing too", read.length === 1 && read[0].standing === true, JSON.stringify(read));
    lines.push(line("Bo", "hello"));
    await sleep(40);
    check("page: a line written once the list stands is not", read.length === 2 && !read[1].standing, JSON.stringify(read));
    fallback.destroy();
    (globalThis as any).APP = app;
    (globalThis as any).document = before;
  }

  // ── the page, while its list is still empty for a few looks ──
  {
    const el = (selectors: Record<string, any>) => ({ querySelector: (s: string) => selectors[s] ?? null });
    const line = (sender: string, text: string) => el({ [jitsiChatSenderSelectors[0]]: { textContent: sender }, [jitsiChatTextSelectors[0]]: { textContent: text } });
    const lines: any[] = [];
    const app = (globalThis as any).APP, before = (globalThis as any).document;
    (globalThis as any).APP = undefined;
    (globalThis as any).document = el({ [jitsiChatContainerSelectors[0]]: { querySelectorAll: (s: string) => (s === jitsiChatMessageSelectors[0] ? lines : []) } });
    const read: JitsiChatMessage[] = [];
    const fallback = createJitsiChat({ pollMs: 10, settleMs: 120, onMessage: (m) => read.push(m) });
    await sleep(40);
    lines.push(line("Ada", "stop"));
    await sleep(40);
    check("page: a line drawn after some empty looks is standing", read.length === 1 && read[0].standing === true, JSON.stringify(read));
    await sleep(200);
    lines.push(line("Bo", "hello"));
    await sleep(40);
    check("page: a line written once the list has stood still is not", read.length === 2 && !read[1].standing, JSON.stringify(read));
    fallback.destroy();
    (globalThis as any).APP = app;
    (globalThis as any).document = before;
  }

  // ── the page-reading fallback has selectors ──
  for (const [name, arr] of Object.entries({ jitsiChatContainerSelectors, jitsiChatMessageSelectors, jitsiChatSenderSelectors, jitsiChatTextSelectors })) {
    check(`${name} exported non-empty`, Array.isArray(arr) && arr.length > 0);
  }

  if (failed) { console.error(`\n❌ jitsi chat: ${failed} check(s) FAILED.`); process.exit(1); }
  console.log("\n✅ jitsi chat: all checks passed");
}

void main();
