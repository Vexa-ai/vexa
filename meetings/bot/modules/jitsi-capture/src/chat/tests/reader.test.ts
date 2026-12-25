/**
 * The chat against a fake app state: earlier messages are not emitted, a new one is emitted once even when the
 * app replaces its list, the bot's own never; and a message sent goes through the conference's own call.
 */
import "../../../../../scripts/test-clock.mjs";
import {
  createJitsiChat, postJitsiChatMessage, sendJitsiChatMessage,
  jitsiChatContainerSelectors, jitsiChatMessageSelectors,
  jitsiChatSenderSelectors, jitsiChatTextSelectors,
} from "../index.js";
import { fakeState, sent, sleep } from "../../tests/fake-app.js";

let failed = 0;
const check = (name: string, cond: boolean, detail = "") => {
  console.log(`  ${cond ? "✅" : "❌"} ${name}${cond ? "" : "  — " + detail}`);
  if (!cond) failed++;
};

async function main() {
  // ── chat: history primes silently; new messages emit once ────────────────────
  fakeState["features/chat"].messages = [
    { id: "m1", displayName: "Alice", message: "hello from before the bot joined", messageType: "remote", timestamp: 1 },
  ];
  const got: Array<{ sender: string; text: string }> = [];
  const lines: string[] = [];
  const chat = createJitsiChat({ pollMs: 10, onMessage: (m) => got.push(m), log: (l) => lines.push(l) });
  await sleep(40);
  check("pre-join history is primed, not emitted", got.length === 0, JSON.stringify(got));

  fakeState["features/chat"].messages = [
    ...fakeState["features/chat"].messages,
    { id: "m2", displayName: "Bob", message: "agenda is in the doc", messageType: "remote", timestamp: 2 },
    { id: "m3", displayName: "", message: "anonymous ping", messageType: "remote", timestamp: 3 },
    { id: "m4", displayName: "Eve", message: "boom", messageType: "error", timestamp: 4 },
    { id: "m5", displayName: "Vexa", message: "sent by the bot itself", messageType: "local", timestamp: 5 },
  ];
  await sleep(40);
  check("new message emitted", got.some((m) => m.sender === "Bob" && m.text === "agenda is in the doc"), JSON.stringify(got));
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

  // ── the page-reading fallback has selectors ──
  for (const [name, arr] of Object.entries({ jitsiChatContainerSelectors, jitsiChatMessageSelectors, jitsiChatSenderSelectors, jitsiChatTextSelectors })) {
    check(`${name} exported non-empty`, Array.isArray(arr) && arr.length > 0);
  }

  if (failed) { console.error(`\n❌ jitsi chat: ${failed} check(s) FAILED.`); process.exit(1); }
  console.log("\n✅ jitsi chat: all checks passed");
}

void main();
