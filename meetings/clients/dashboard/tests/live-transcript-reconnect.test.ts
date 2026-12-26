import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { hooks, render, reset } from "./fake-react";

vi.mock("react", async (actual) => ({ ...(await actual<typeof import("react")>()), ...hooks }));

const getTranscripts = vi.fn(async (..._meeting: string[]) => []);
const bootstrapTranscripts = vi.fn(() => log.push("text replaced"));
const upsertTranscriptSegments = vi.fn(() => log.push("line applied"));
vi.mock("@/lib/api", () => ({ vexaAPI: { getTranscripts: (...meeting: string[]) => getTranscripts(...meeting) } }));
vi.mock("@/stores/auth-store", () => ({ useAuthStore: (pick: (s: object) => unknown) => pick({ token: "key-of-ada" }) }));
vi.mock("@/stores/meetings-store", () => ({
  useMeetingsStore: (pick: (s: object) => unknown) => pick({
    bootstrapTranscripts, upsertTranscriptSegments, updateMeetingStatus: vi.fn(), addChatMessage: vi.fn(),
  }),
}));

/** What happened, in order: each load of the text and each subscribe a socket sent. */
let log: string[];

class FakeSocket {
  readyState = 1;
  url = "ws://gateway.test/ws";
  onopen?: () => Promise<void> | void;
  onclose?: (e: { code: number; reason: string; wasClean: boolean }) => void;
  onmessage?: (e: { data: string }) => void;
  onerror?: unknown;
  send(data: string) {
    if (JSON.parse(data).action === "subscribe") log.push("subscribe");
  }
  close() {}
}
let sockets: FakeSocket[];
/** The key each socket was opened with. */
let keys: (string | null)[];
vi.mock("@/lib/live-socket", () => ({
  openLiveSocket: (_url: string, key: string | null) => {
    keys.push(key);
    const socket = new FakeSocket();
    sockets.push(socket);
    return socket;
  },
}));

beforeEach(() => {
  reset();
  log = [];
  sockets = [];
  keys = [];
  getTranscripts.mockImplementation(async () => {
    log.push("load");
    return [];
  });
  vi.useFakeTimers({ toFake: ["setTimeout", "setInterval", "clearTimeout", "clearInterval"] });
  vi.stubGlobal("WebSocket", { OPEN: 1 });
  vi.stubGlobal("fetch", async () => ({ json: async () => ({ wsUrl: "ws://gateway.test/ws", authToken: "key-of-grace" }) }));
  for (const level of ["log", "warn", "error"] as const) vi.spyOn(console, level).mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function follow() {
  const { useLiveTranscripts } = await import("@/hooks/use-live-transcripts");
  render(() => useLiveTranscripts({ platform: "google_meet", nativeId: "abc-defg-hij", meetingId: "7", isActive: true }));
  await vi.advanceTimersByTimeAsync(0);
}

/** The newest socket is cut off with `code`, and the page waits as long as it would. */
async function lose(code: number) {
  const socket = sockets.at(-1)!;
  socket.readyState = 3;
  socket.onclose!({ code, reason: "", wasClean: false });
  await vi.advanceTimersByTimeAsync(60_000);
}

async function openThenLose(code: number) {
  await sockets.at(-1)!.onopen!();
  await lose(code);
}

describe("the live text of a meeting", () => {
  it("is loaded again after the socket was lost, once following has resumed", async () => {
    await follow();
    await openThenLose(1006);
    expect(sockets).toHaveLength(2);
    await sockets[1].onopen!();
    expect(log).toEqual(["load", "text replaced", "subscribe", "subscribe", "load", "text replaced"]);
  });

  it("is that of the meeting on the page, each time it is loaded, whatever else its link was used for", async () => {
    getTranscripts.mockClear();
    await follow();
    await openThenLose(1006);
    await sockets[1].onopen!();
    expect(getTranscripts.mock.calls).toEqual([
      ["google_meet", "abc-defg-hij", "7"],
      ["google_meet", "abc-defg-hij", "7"],
    ]);
  });

  it("keeps a line said while it is being loaded again, on top of the loaded text", async () => {
    await follow();
    await openThenLose(1006);
    const line = { type: "transcript", speaker: "Ada", confirmed: [{ segment_id: "s9", text: "said meanwhile", absolute_start_time: "2026-01-01T10:00:00Z" }], pending: [] };
    getTranscripts.mockImplementationOnce(async () => {
      log.push("load");
      sockets[1].onmessage!({ data: JSON.stringify(line) });
      return [];
    });
    await sockets[1].onopen!();
    expect(log.slice(-4)).toEqual(["subscribe", "load", "text replaced", "line applied"]);
  });

  it("keeps trying to reconnect while the network stays down, for as long as the page is open", async () => {
    await follow();
    await openThenLose(1006);
    for (let i = 0; i < 14; i++) await lose(1006);
    expect(sockets).toHaveLength(16);
  });

  it("opens with the key of the person signed in now, not one this browser kept from an earlier sign-in", async () => {
    await follow();
    await openThenLose(1006);
    expect(keys).toEqual(["key-of-grace", "key-of-grace"]);
  });

  it("waits as the join page does, spread at random so many pages do not return at once", async () => {
    vi.spyOn(Math, "random").mockReturnValue(0);
    await follow();
    await sockets[0].onopen!();
    const socket = sockets[0];
    socket.readyState = 3;
    socket.onclose!({ code: 1006, reason: "", wasClean: false });
    await vi.advanceTimersByTimeAsync(1_499);
    expect(sockets).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(sockets).toHaveLength(2);
  });

  it("stops trying when the gateway refuses the key", async () => {
    await follow();
    await openThenLose(4403);
    expect(sockets).toHaveLength(1);
  });
});
