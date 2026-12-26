import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Chunk } from "@/lib/room/framer";
import type { SocketLike } from "@/lib/room/sender";

const mic = { open: [] as { hear: (chunk: Chunk) => void; closed: boolean }[], refused: false, opensIn: 0 };
vi.mock("@/lib/room/microphone", () => ({
  async openMicrophone(hear: (chunk: Chunk) => void, closed: AbortSignal) {
    if (mic.refused) throw new Error("refused");
    const one = { hear, closed: closed.aborted };
    closed.addEventListener("abort", () => { one.closed = true; });
    mic.open.push(one);
    if (mic.opensIn) await new Promise((open) => setTimeout(open, mic.opensIn));
  },
}));

const newPage = () => Object.assign(new EventTarget(), { visibilityState: "visible" });
let page = newPage();
let me = 7;
let notes = 0;
/** The person's switch for recording a room, as Vexa answers it. */
let switchedOn = true;
/** Vexa no longer answers on the sound socket. */
let silent = false;
/** How long Vexa takes to make a note. */
let postDelay = 0;
/** What Vexa answers when the voices of a part are withdrawn. */
let voicesAnswer: { status: number; body: object } = { status: 200, body: {} };
/** The answers to the next requests to delete; 200 after them. */
let deletes: number[] = [];
const deleted: string[] = [];
let status = { status: "active", data: {} as object };
/** The text of a note that ended with a Stop reaches to that Stop. */
let segments: object[] = [];
const stored = new Map<string, string>();
let room: typeof import("@/lib/room/recorder");
let auth: (typeof import("@/stores/auth-store"))["useAuthStore"];

class FakeSocket implements SocketLike {
  onmessage: SocketLike["onmessage"] = null;
  onclose: SocketLike["onclose"] = null;
  got = 0;
  constructor(public url: string) {
    sockets.push(this);
    setTimeout(() => this.say({ type: "ready", max_duration_sec: 1800, received_sec: 0 }), 10);
  }
  say(message: object) { this.onmessage?.({ data: JSON.stringify(message) }); }
  close() {}
  send(data: string | ArrayBuffer) {
    if (silent) return;
    if (typeof data !== "string") {
      if (++this.got % 10 === 0) setTimeout(() => this.say({ type: "progress", received_sec: this.got / 10 }), 10);
      return;
    }
    const type = JSON.parse(data).type === "stop" ? "stopped" : "pong";
    if (type === "stopped" && status.status === "active") {
      status = { status: "completed", data: { completion_reason: "stopped" } };
      const at = new Date().toISOString();
      segments = [{ start: 0, end: 1, text: "said", speaker: "Room", language: "en", absolute_start_time: at, absolute_end_time: at }];
    }
    setTimeout(() => this.say({ type, received_sec: this.got / 10 }), 10);
  }
}
let sockets: FakeSocket[] = [];

beforeEach(async () => {
  vi.useFakeTimers();
  Object.assign(mic, { open: [], refused: false, opensIn: 0 });
  deletes = [];
  me = 7; notes = 0; switchedOn = true; postDelay = 0; silent = false; voicesAnswer = { status: 200, body: {} }; sockets = []; deleted.length = 0; stored.clear();
  status = { status: "active", data: {} };
  segments = [];
  page = newPage();
  vi.stubGlobal("document", page);
  vi.stubGlobal("window", new EventTarget());
  vi.stubGlobal("location", { protocol: "https:", host: "dashboard.example.com" });
  vi.stubGlobal("localStorage", { getItem: (k: string) => stored.get(k) ?? null, setItem: (k: string, v: string) => stored.set(k, v), removeItem: (k: string) => stored.delete(k) });
  vi.stubGlobal("WebSocket", FakeSocket);
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url === "/api/auth/me") return Response.json({ user: { id: me } });
    if (url === "/api/auth/logout") return Response.json({});
    if (url === "/api/vexa/user/settings") return Response.json({ settings: { in_person: switchedOn ? "in-person.v2" : "" } });
    if (init?.method === "DELETE" && url.includes("/voices")) {
      if (voicesAnswer.status === 200) deleted.push(url);
      return Response.json(voicesAnswer.body, { status: voicesAnswer.status });
    }
    if (init?.method === "DELETE") {
      const answer = url.includes("/meetings/") && !url.includes("/voices") ? deletes.shift() ?? 200 : 200;
      if (answer === 200) deleted.push(url);
      return Response.json({}, { status: answer });
    }
    // A part's name is written by POST …/annotate; only the other POSTs start a part.
    if (init?.method === "POST" && url.endsWith("/annotate")) return Response.json({});
    if (init?.method === "POST") { notes++; if (postDelay) await new Promise((made) => setTimeout(made, postDelay)); }
    return Response.json({ id: notes, platform: "voice_note", native_meeting_id: `vn-${notes}`, created_at: "2026-01-01T10:00:00Z", segments, ...status });
  });
  vi.resetModules();
  room = await import("@/lib/room/recorder");
  auth = (await import("@/stores/auth-store")).useAuthStore;
  // The sign-in form gives the id as text, the server as a number.
  auth.setState({ user: { id: "7" } as never });
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

const state = () => room.useRoomRecording.getState();
async function talk(sec: number) {
  for (let i = 0; i < sec * 10; i++) {
    mic.open.at(-1)!.hear({ pcm: new Float32Array(1600).fill(0.3), rate: 16_000, at: Date.now() });
    await vi.advanceTimersByTimeAsync(100);
  }
}
async function start() {
  const started = room.startRecording();
  await vi.advanceTimersByTimeAsync(10);
  await started;
}

// Some of these play a long recording.
vi.setConfig({ testTimeout: 30_000 });

describe("a room recording", () => {
  it("starts, pauses with the microphone closed, resumes and ends", async () => {
    await start();
    await talk(5);
    expect(state()).toMatchObject({ phase: "recording", hearing: true, connected: true });
    expect(sockets[0].url).toBe("wss://dashboard.example.com/voice-notes/vn-1/stream");

    room.pauseRecording();
    expect(mic.open[0].closed).toBe(true);
    await vi.advanceTimersByTimeAsync(30_000);
    await room.resumeRecording();
    await talk(5);
    const stopped = room.stopRecording();
    expect(mic.open[1].closed).toBe(true);
    await vi.advanceTimersByTimeAsync(5_000);
    await stopped;
    expect(state()).toMatchObject({ phase: "done", problem: null, missed: [] });
    expect(sockets[0].got).toBeGreaterThanOrEqual(99);
    expect(stored.has("vexa-room-recording")).toBe(false);
  });

  it("makes no meeting when recording a room is switched off for the account", async () => {
    switchedOn = false;
    await start();
    await talk(2);
    expect(notes).toBe(0);
    expect(state().phase).not.toBe("recording");
    expect(state().problem).toContain("switched off");
  });

  it("records no more parts once switched off in another tab", async () => {
    await start();
    await talk(2);
    expect(notes).toBe(1);
    switchedOn = false;
    // The next part is asked for when the first one is full; here, by its own end.
    sockets[0].say({ type: "error", error: "max_duration" });
    await talk(5);
    expect(notes).toBe(1);
    expect(state().phase).toBe("done");
    expect(state().problem).toContain("switched off");
  });

  it("takes a «no» to voices as done only when Vexa says so", async () => {
    const part = { id: "1", nativeId: "vn-1" };
    const withdraw = async () => {
      const done = room.withdrawAllVoices([part]);
      await vi.advanceTimersByTimeAsync(60_000);
      return done;
    };
    voicesAnswer = { status: 200, body: { voices: { state: "withdrawn" } } };
    expect(await withdraw()).toBe(true);
    // The meeting is gone: nothing is left to label.
    voicesAnswer = { status: 404, body: { detail: { reason: "not_found", message: "no such voice note" } } };
    expect(await withdraw()).toBe(true);
    // No such route: nothing took the «no», so the page must not say it did.
    voicesAnswer = { status: 404, body: { detail: "Not Found" } };
    expect(await withdraw()).toBe(false);
    voicesAnswer = { status: 502, body: { detail: "bad gateway" } };
    expect(await withdraw()).toBe(false);
  });

  it("makes no meeting when the microphone is refused", async () => {
    mic.refused = true;
    await start();
    expect(state()).toMatchObject({ phase: "idle" });
    expect(state().problem).toContain("microphone is not allowed");
    expect(notes).toBe(0);
  });

  it("counts the seconds loud enough to be speech", async () => {
    await start();
    await talk(5);
    const { loudSec, heardSec } = state();
    expect(loudSec).toBeCloseTo(heardSec, 0);
  });

  it("says that it hears nothing, asks for the microphone again and names the time it missed", async () => {
    await start();
    await talk(5);
    await vi.advanceTimersByTimeAsync(4_500);
    expect(state().hearing).toBe(false);
    await vi.advanceTimersByTimeAsync(5_000);
    expect(mic.open.length).toBeGreaterThan(1);
    await talk(2);
    expect(state().hearing).toBe(true);
    const [gap, ...more] = state().missed;
    expect(more).toEqual([]);
    expect((gap.to - gap.from) / 1000).toBeCloseTo(9.5, 0);
  });

  it("does not ask for the microphone from the background", async () => {
    await start();
    await talk(5);
    page.visibilityState = "hidden";
    await vi.advanceTimersByTimeAsync(60_000);
    expect(mic.open.length).toBe(1);
    page.visibilityState = "visible";
    page.dispatchEvent(new Event("visibilitychange"));
    expect(mic.open.length).toBe(2);
  });

  it("ends, with the microphone closed, when it was stopped elsewhere", async () => {
    await start();
    status = { status: "completed", data: { completion_reason: "stopped", stop_requested: true } };
    await talk(12);
    expect(state().phase).toBe("done");
    expect(state().problem).toContain("This recording was stopped from another place.");
    expect(mic.open.every((one) => one.closed)).toBe(true);
  });

  it("goes on when the server confirms the same person, and forgets the sound when they sign out", async () => {
    await start();
    await talk(2);
    auth.setState({ user: { id: 7 } as never });
    expect(state().phase).toBe("recording");
    await auth.getState().logout();
    // The next person at this device sees nothing of it.
    expect(state()).toMatchObject({ phase: "idle", parts: [] });
    expect(mic.open.every((one) => one.closed)).toBe(true);
  });

  it("pauses with the microphone closed when the sign-in ends", async () => {
    await start();
    await talk(2);
    auth.setState({ user: null });
    await vi.advanceTimersByTimeAsync(2_000);
    expect(state()).toMatchObject({ phase: "paused", problem: "Your sign-in ended, so the recording is paused." });
    expect(mic.open.every((one) => one.closed)).toBe(true);
  });

  it("puts nothing into the account of another person who signed in in another tab", async () => {
    me = 8;
    await start();
    expect(notes).toBe(0);
    expect(state().phase).toBe("idle");
  });

  it("leaves a trace without sound or words for a page the browser closed, and only for its owner", async () => {
    await start();
    await talk(3);
    expect(Object.keys(JSON.parse(stored.get("vexa-room-recording")!)).sort()).toEqual(["at", "owner", "startedAt", "waitingSec"]);
    expect(room.readTrace()).not.toBeNull();
    auth.setState({ user: { id: "7" } as never });
    expect(room.readTrace()?.owner).toBe("7");
    stored.set("vexa-room-recording", JSON.stringify({ ...room.readTrace(), owner: "8" }));
    expect(room.readTrace()).toBeNull();
  });

  it("records nothing when the sign-in ends while it starts", async () => {
    mic.opensIn = 500;
    const started = room.startRecording();
    await vi.advanceTimersByTimeAsync(100);
    auth.setState({ user: null });
    await vi.advanceTimersByTimeAsync(5_000);
    await started;
    expect(state()).toMatchObject({ phase: "idle", problem: "Your sign-in ended, so nothing is being recorded." });
    expect(mic.open.every((one) => one.closed)).toBe(true);
    expect(notes).toBe(0);
  });

  it("stays paused when the sign-in ends while Resume opens the microphone", async () => {
    await start();
    await talk(2);
    room.pauseRecording();
    mic.opensIn = 500;
    const resumed = room.resumeRecording();
    await vi.advanceTimersByTimeAsync(100);
    auth.setState({ user: null });
    await vi.advanceTimersByTimeAsync(5_000);
    await resumed;
    expect(state().phase).toBe("paused");
    expect(mic.open.every((one) => one.closed)).toBe(true);
  });

  it("closes a microphone that is still opening when Cancel is pressed", async () => {
    mic.opensIn = 60_000;
    void room.startRecording();
    await vi.advanceTimersByTimeAsync(100);
    room.discardUnsent();
    expect(mic.open[0].closed).toBe(true);
    expect(state().phase).toBe("idle");
  });

  it("does not listen again by itself after a long absence, and names the time it missed", async () => {
    await start();
    await talk(5);
    page.visibilityState = "hidden";
    await vi.advanceTimersByTimeAsync(3 * 3_600_000);
    page.visibilityState = "visible";
    page.dispatchEvent(new Event("visibilitychange"));
    expect(state().phase).toBe("paused");
    expect(state().problem).toContain("Tell everyone in the room again");
    expect(state().missed.length).toBe(1);
    expect(mic.open.length).toBe(1);
    expect(mic.open[0].closed).toBe(true);
  });

  it("pauses when nobody has spoken for a long time", async () => {
    await start();
    await talk(5);
    for (let i = 0; i < 15 * 60 * 10 + 20 && state().phase === "recording"; i++) {
      mic.open[0].hear({ pcm: new Float32Array(1600).fill(0.001), rate: 16_000, at: Date.now() });
      await vi.advanceTimersByTimeAsync(100);
    }
    expect(state().phase).toBe("paused");
    expect(state().problem).toContain("Nobody spoke");
    await room.resumeRecording();
    expect(state().phase).toBe("recording");
  });

  it("ends for everybody when someone says no, and deletes what was written once Vexa lets it", async () => {
    await start();
    await talk(5);
    deletes = [409];
    room.refuseRecording();
    expect(mic.open[0].closed).toBe(true);
    expect(state()).toMatchObject({ phase: "done", refused: "kept" });
    const sent = sockets[0].got;
    expect(deleted.filter((url) => !url.includes("/voices"))).toEqual(["/api/vexa/bots/voice_note/vn-1"]);
    const all = room.deleteRefused();
    expect(state().refused).toBe("deleting");
    await vi.advanceTimersByTimeAsync(10_000);
    await all;
    expect(state()).toMatchObject({ refused: "deleted", deleteLater: false });
    expect(deleted.filter((url) => url.includes("/meetings/") && !url.includes("/voices"))).toEqual(["/api/vexa/meetings/voice_note/vn-1?meeting_id=1"]);
    // The voices of what was said are withdrawn too, whether or not the text is deleted.
    expect(deleted).toContain("/api/vexa/meetings/voice_note/vn-1/voices?meeting_id=1");
    expect(sockets[0].got).toBe(sent);
  });

  it("lets the page close once Vexa has taken the deletion for after the end", async () => {
    await start();
    await talk(5);
    deletes = [202];
    room.refuseRecording();
    const all = room.deleteRefused();
    await vi.advanceTimersByTimeAsync(1_000);
    await all;
    // Vexa deletes it itself once the note has stopped: nothing waits on this page.
    expect(state()).toMatchObject({ refused: "deleted", deleteLater: true });
    expect(deletes).toEqual([]);
  });

  it("deletes a part that Vexa made only after someone said no", async () => {
    postDelay = 2_000;
    const started = room.startRecording();
    await vi.advanceTimersByTimeAsync(500);
    expect(notes).toBe(1);
    room.refuseRecording();
    await vi.advanceTimersByTimeAsync(10_000);
    await started;
    // No sound reached it, but it would stay in the list of meetings.
    expect(deleted).toContain("/api/vexa/bots/voice_note/vn-1");
    expect(deleted).toContain("/api/vexa/meetings/voice_note/vn-1?meeting_id=1");
  });

  it("ends by itself after four hours, and keeps what the stop had to say", async () => {
    await start();
    await talk(2);
    room.pauseRecording();
    silent = true;
    await vi.advanceTimersByTimeAsync(4 * 3_600_000);
    for (let i = 0; i < 20 && state().phase !== "finishing"; i++) await vi.advanceTimersByTimeAsync(1_000);
    expect(state().phase).toBe("finishing");
    room.discardUnsent("You chose not to wait.");
    await vi.advanceTimersByTimeAsync(5_000);
    expect(state().phase).toBe("done");
    expect(state().problem).toContain("four hours");
    expect(state().problem).toContain("You chose not to wait.");
  });

  it("does not call it deleted when another person has signed in in another tab", async () => {
    await start();
    await talk(5);
    room.refuseRecording();
    me = 8;
    await room.deleteRefused();
    expect(state().refused).toBe("failed");
    expect(deleted.filter((url) => url.includes("/meetings/") && !url.includes("/voices"))).toEqual([]);
  });

  it("shows nothing of an ended recording to the next person", async () => {
    await start();
    await talk(5);
    room.refuseRecording();
    auth.setState({ user: { id: "8" } as never });
    expect(state()).toMatchObject({ phase: "idle", parts: [], refused: null });
  });

  it("cancels when Stop is pressed while it starts", async () => {
    mic.opensIn = 60_000;
    void room.startRecording();
    await vi.advanceTimersByTimeAsync(100);
    await room.stopRecording();
    expect(mic.open[0].closed).toBe(true);
    expect(state().phase).toBe("idle");
  });
});
