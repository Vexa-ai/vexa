import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Frame } from "@/lib/room/framer";
import { createSender, MAX_KEPT, type Note, type SocketLike } from "@/lib/room/sender";

/**
 * Vexa as the sender meets it: it counts the sound of each note, tells the count about once a
 * second, takes sound on an open connection even after the note's bot has ended, and refuses a new
 * connection to a note that ended. `read` is what a bot read: the only sound that becomes text. Stop only
 * marks the end of the sound: the note ends when its bot has read up to there.
 */
function vexa({ cap = 1800 } = {}) {
  const notes = new Map<string, { note: Note; got: number[]; read: number[]; status: string; reason?: string; stopRequested?: boolean; dead?: boolean; marked?: boolean }>();
  const sockets = new Set<SocketLike & { server: (message: object) => void }>();
  let online = true;
  const world = {
    notes, sockets, refuse: null as Error | null, neverStarts: false,
    all: () => [...notes.values()],
    last: () => [...notes.values()].at(-1)!,
    read: () => [...notes.values()].flatMap((n) => n.read),
    /** The bot reads up to the end marker and leaves. */
    finish(row: { status: string; reason?: string; dead?: boolean }) {
      setTimeout(() => { if (row.status === "active" && !row.dead) Object.assign(row, { status: "completed", reason: "stopped" }); }, 500);
    },
    end(id: string, status: string, reason?: string) {
      Object.assign(notes.get(id)!, { status, reason });
    },
    online(value: boolean) {
      online = value;
      if (!value) for (const socket of [...sockets]) { sockets.delete(socket); socket.onclose?.(); }
    },
    /** The network is gone and the socket does not know: nothing arrives and nothing is said. */
    silent: false,
    /** What the phone's network buffers hold of a dead connection arrives after all, once the next one is open. */
    late: null as null | number[],
    deps: {
      now: Date.now,
      onChange: () => {},
      onStoppedElsewhere: vi.fn(),
      onUnconfirmed: vi.fn(),
      stopNote: vi.fn(async ({ id }: Note) => { Object.assign(notes.get(id)!, { status: "completed", reason: "stopped", stopRequested: true }); }),
      async createNote(): Promise<Note> {
        if (!online) throw new Error("offline");
        if (world.refuse) throw world.refuse;
        const nativeId = `vn-${notes.size + 1}`;
        const row: typeof notes extends Map<string, infer R> ? R : never = { note: { id: nativeId, nativeId }, got: [], read: [], status: "requested" };
        notes.set(nativeId, row);
        setTimeout(() => {
          if (row.status !== "requested") return;
          row.status = world.neverStarts ? "failed" : "active";
          if (row.status === "active") row.read = [...row.got];
          if (row.marked) world.finish(row);
        }, 2_000);
        return row.note;
      },
      async noteState({ id }: Note) {
        if (!online || world.silent) throw new Error("offline");
        const { status, reason, stopRequested } = notes.get(id)!;
        return { status, reason, stopRequested };
      },
      async writtenUntil({ id }: Note) {
        if (!online || world.silent) throw new Error("offline");
        const { read } = notes.get(id)!;
        return read.length ? Math.max(...read) + 1 : null;
      },
      openSocket(id: string): SocketLike {
        const row = notes.get(id)!;
        let reported = 0;
        const socket = {
          onmessage: null, onclose: null,
          server(message: object) { setTimeout(() => { if (sockets.has(socket)) socket.onmessage?.({ data: JSON.stringify(message) }); }, 20); },
          close() { sockets.delete(socket); },
          send(data: string | ArrayBuffer) {
            if (world.late && sockets.has(socket) && world.silent && typeof data !== "string") world.late.push(new DataView(data).getFloat64(4, true));
            if (!sockets.has(socket) || world.silent) return;
            if (typeof data !== "string") {
              const number = new DataView(data).getFloat64(4, true);
              if (row.got.length >= cap * 10) {
                row.marked = true; world.finish(row);
                return socket.server({ type: "error", error: "max_duration" });
              }
              row.got.push(number);
              if (row.status === "active" && !row.dead && !row.marked) row.read.push(number);
              if (row.got.length - reported >= 10) { reported = row.got.length; socket.server({ type: "progress", received_sec: reported / 10 }); }
            } else if (JSON.parse(data).type === "stop") {
              row.marked = true; world.finish(row);
              socket.server({ type: "stopped", received_sec: row.got.length / 10 });
            } else socket.server({ type: "pong" });
          },
        } as SocketLike & { server: (message: object) => void };
        setTimeout(() => {
          if (!online) return socket.onclose?.();
          sockets.add(socket);
          if (world.silent) return;
          if (["requested", "active"].includes(row.status)) {
            reported = row.got.length;
            socket.server({ type: "ready", max_duration_sec: cap, received_sec: row.got.length / 10 });
            const { late } = world;
            world.late = null;
            if (late) setTimeout(() => { row.got.push(...late); row.read.push(...late); }, 1_500);
          } else socket.server({ type: "error", error: "not_found" });
        }, 50);
        return socket;
      },
    },
  };
  return world;
}

/** Frame number `n` carries n as its time, so what a bot read can be compared with what was said. */
let said = 0;
const frame = (loud = true): Frame => ({ at: said++, pcm: new Int16Array(1600).fill(loud ? 5000 : 0) });
async function speak(sender: ReturnType<typeof createSender>, sec: number, loud = true) {
  for (let i = 0; i < sec * 10; i++) { sender.push(frame(loud)); await vi.advanceTimersByTimeAsync(100); }
}
async function finish(sender: ReturnType<typeof createSender>) {
  let done = false;
  void sender.finish().then(() => { done = true; });
  for (let i = 0; i < 1200 && !done; i++) await vi.advanceTimersByTimeAsync(100);
  expect(done).toBe(true);
}
const everything = () => Array.from({ length: said }, (_, i) => i);

beforeEach(() => { vi.useFakeTimers(); said = 0; });
afterEach(() => vi.useRealTimers());

// Some of these play a long recording.
vi.setConfig({ testTimeout: 30_000 });

describe("sending the sound of a room", () => {
  it("sends every frame once, in order, and stops the note", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 20.3);
    await finish(sender);
    expect(world.read()).toEqual(everything());
    expect(world.last().status).toBe("completed");
    expect(sender.state()).toMatchObject({ connected: false, waitingSec: 0 });
  });

  it("goes on in the same note after a short loss of the network, with nothing lost or said twice", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 10.7);
    world.online(false);
    await speak(sender, 30);
    expect(sender.state().connected).toBe(false);
    expect(sender.state().waitingSec).toBeGreaterThan(29);
    world.online(true);
    await speak(sender, 30);
    await finish(sender);
    expect(world.notes.size).toBe(1);
    expect(world.read()).toEqual(everything());
  });

  it("notices a connection that only looks open", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 10);
    world.silent = true;
    await speak(sender, 20);
    expect(sender.state().connected).toBe(false);
    world.silent = false;
    await speak(sender, 40);
    await finish(sender);
    expect(world.read()).toEqual(everything());
  });

  it("starts the next part when the note ended while the network was gone", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 10);
    world.online(false);
    await speak(sender, 130);
    world.end("vn-1", "completed", "left_alone");
    world.online(true);
    await speak(sender, 60);
    await finish(sender);
    expect(world.notes.size).toBe(2);
    expect([...new Set(world.read())]).toEqual(everything());
    // What arrived is confirmed about once a second: that much may be written down twice.
    expect(world.read().length - said).toBeLessThanOrEqual(15);
  });

  it("starts the next part before the limit of a note, at a quiet moment", async () => {
    const world = vexa({ cap: 100 });
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 96);
    expect(world.notes.size).toBe(1);
    await speak(sender, 1, false);
    await speak(sender, 20);
    expect(world.notes.size).toBe(2);
    await speak(sender, 200);
    await finish(sender);
    expect(world.read()).toEqual(everything());
    expect(world.all().every((n) => n.got.length <= 980)).toBe(true);
  });

  it("sends again what an ended bot was given and did not read", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 25);
    world.end("vn-1", "failed");
    await speak(sender, 40);
    await finish(sender);
    expect(world.notes.size).toBe(2);
    expect([...new Set(world.read())]).toEqual(everything());
    // Said twice at most: what came between two looks at the bot.
    expect(world.read().length - said).toBeLessThanOrEqual(1);
  });

  it("sends the end again when its bot never came to work after Stop", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    world.neverStarts = true;
    await sender.start();
    await speak(sender, 1.5);
    const done = vi.fn();
    void sender.finish().then(done);
    await vi.advanceTimersByTimeAsync(6_000);
    expect(world.notes.get("vn-1")).toMatchObject({ status: "failed", marked: true, read: [] });
    expect(done).not.toHaveBeenCalled();
    world.neverStarts = false;
    await vi.advanceTimersByTimeAsync(30_000);
    expect(done).toHaveBeenCalled();
    expect([...new Set(world.read())]).toEqual(everything());
  });

  it("sends again what a bot did not read that ended just before Stop", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 21);
    world.end("vn-1", "completed", "left_alone");
    await speak(sender, 6);
    await finish(sender);
    expect(world.notes.size).toBe(2);
    expect([...new Set(world.read())]).toEqual(everything());
  });

  it("loses nothing when a bot died and Vexa took five minutes to notice", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 700);
    world.last().dead = true;
    await speak(sender, 330);
    world.end("vn-1", "failed");
    await speak(sender, 30);
    await finish(sender);
    expect([...new Set(world.read())].sort((a, b) => a - b)).toEqual(everything());
  });

  it("sends the end of a part again, before the newer sound, when its bot died after the part's Stop", async () => {
    const world = vexa({ cap: 100 });
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 90);
    world.last().dead = true;
    await speak(sender, 25);
    expect(world.notes.size).toBe(2);
    world.end("vn-1", "failed");
    await speak(sender, 60);
    await finish(sender);
    expect(world.notes.size).toBe(4);
    expect([...new Set(world.read())].sort((a, b) => a - b)).toEqual(everything());
  });

  it("stops the new part too when someone had stopped the one before it", async () => {
    const world = vexa({ cap: 100 });
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 97.5);
    world.last().stopRequested = true;
    await speak(sender, 10);
    expect(world.deps.onStoppedElsewhere).toHaveBeenCalledTimes(1);
    expect(sender.push(frame())).toBe(false);
    expect(world.last()).toMatchObject({ status: "completed", reason: "stopped" });
  });

  it("keeps the sound and tries less and less often when no bot starts", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    world.neverStarts = true;
    await sender.start();
    await speak(sender, 120);
    expect(world.notes.size).toBeLessThan(8);
    expect(sender.state().trouble).toContain("could not start");
    world.neverStarts = false;
    await speak(sender, 120);
    await finish(sender);
    expect([...new Set(world.read())]).toEqual(expect.arrayContaining(everything()));
  });

  it("never starts a new part after someone stopped or deleted the running one", async () => {
    for (const [status, reason] of [["completed", "stopped"], ["failed", "stopped"], ["stopping", undefined], ["deleted", undefined]] as const) {
      const world = vexa();
      const sender = createSender(world.deps);
      await sender.start();
      await speak(sender, 10);
      world.end("vn-1", status, reason);
      world.last().stopRequested = status !== "deleted";
      await speak(sender, 60);
      expect(world.deps.onStoppedElsewhere).toHaveBeenCalledTimes(1);
      expect(world.notes.size).toBe(1);
      expect(sender.push(frame())).toBe(false);
    }
  });

  it("goes on when a restart of its server ended the bot, and sends again what it did not read", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 25);
    world.last().dead = true;
    await speak(sender, 8);
    world.end("vn-1", "completed", "stopped");
    await speak(sender, 30);
    await finish(sender);
    expect(world.deps.onStoppedElsewhere).not.toHaveBeenCalled();
    expect(world.notes.size).toBe(2);
    expect([...new Set(world.read())]).toEqual(everything());
  });

  it("says how much of the end may be missing when a restart ended the bot just before Stop", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 25);
    world.last().dead = true;
    await speak(sender, 5);
    setTimeout(() => world.end("vn-1", "completed", "stopped"), 1_000);
    await finish(sender);
    expect(world.deps.onUnconfirmed).toHaveBeenCalledTimes(1);
    expect(world.deps.onUnconfirmed).toHaveBeenCalledWith(5);
  });

  it("says nothing of a quiet end, or of a cough without a text", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 25);
    world.last().dead = true;
    await speak(sender, 1);
    await speak(sender, 8, false);
    setTimeout(() => world.end("vn-1", "completed", "stopped"), 1_000);
    await finish(sender);
    expect(world.deps.onUnconfirmed).not.toHaveBeenCalled();
  });

  it("sends what waits after Stop, once the network is back", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 10);
    world.online(false);
    await speak(sender, 5);
    const done = vi.fn();
    void sender.finish().then(done);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(done).not.toHaveBeenCalled();
    world.online(true);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(done).toHaveBeenCalled();
    expect(world.read()).toEqual(everything());
  });

  it("sends the end again when Stop was pressed on a dead connection and the note then ended by itself", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 30);
    world.silent = true;
    await speak(sender, 3);
    const done = vi.fn();
    void sender.finish().then(done);
    await vi.advanceTimersByTimeAsync(150_000);
    expect(done).not.toHaveBeenCalled();
    world.end("vn-1", "completed", "left_alone");
    world.silent = false;
    await vi.advanceTimersByTimeAsync(60_000);
    expect(done).toHaveBeenCalled();
    expect([...new Set(world.read())]).toEqual(everything());
    expect(world.deps.onUnconfirmed).not.toHaveBeenCalled();
  });

  it("says how much was not confirmed when the answer to Stop was lost", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 30);
    world.silent = true;
    await speak(sender, 3);
    const done = vi.fn();
    void sender.finish().then(done);
    await vi.advanceTimersByTimeAsync(15_000);
    world.end("vn-1", "completed", "stopped");
    world.silent = false;
    await vi.advanceTimersByTimeAsync(60_000);
    expect(done).toHaveBeenCalled();
    expect(world.notes.size).toBe(1);
    const [sec] = world.deps.onUnconfirmed.mock.calls[0];
    expect(sec).toBeGreaterThanOrEqual(3);
    expect(sec).toBeLessThan(4.5);
  });

  it("loses nothing when frames of a lost connection arrive late and are counted twice", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 10);
    world.late = [];
    world.silent = true;
    await speak(sender, 20);
    world.silent = false;
    await speak(sender, 40);
    world.silent = true;
    await speak(sender, 20);
    world.silent = false;
    await speak(sender, 60);
    await finish(sender);
    expect(world.last().got.length).toBeGreaterThan(said);
    expect([...new Set(world.read())].sort((a, b) => a - b)).toEqual(everything());
  });

  it("obeys a Stop from another place at once, also while the bot is still leaving", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 10);
    Object.assign(world.last(), { status: "stopping", stopRequested: true });
    await speak(sender, 12);
    expect(world.deps.onStoppedElsewhere).toHaveBeenCalledTimes(1);
    expect(sender.push(frame())).toBe(false);
  });

  it("stops the note it no longer wants, whether it is open, opening or still being made", async () => {
    for (const wait of [0, 30, 5_000]) {
      const world = vexa();
      const { createNote } = world.deps;
      world.deps.createNote = async () => { const note = await createNote(); await new Promise((r) => setTimeout(r, 20)); return note; };
      const sender = createSender(world.deps);
      const started = sender.start();
      await vi.advanceTimersByTimeAsync(wait);
      sender.abandon();
      await vi.advanceTimersByTimeAsync(100);
      await started;
      expect(world.last()).toMatchObject({ status: "completed", reason: "stopped" });
      expect(world.deps.stopNote).toHaveBeenCalledTimes(1);
    }
  });

  it("opens no new note while paused, and goes on after a long pause", async () => {
    const world = vexa({ cap: 100 });
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 10);
    sender.pause(true);
    await vi.advanceTimersByTimeAsync(600_000);
    expect(world.notes.size).toBe(1);
    expect(world.last().status).toBe("completed");
    sender.pause(false);
    await speak(sender, 10);
    await finish(sender);
    expect(world.notes.size).toBe(2);
    expect(world.read()).toEqual(everything());
  });

  it("records nothing when Vexa refuses the first note", async () => {
    const world = vexa();
    world.refuse = new Error("no seat");
    const sender = createSender(world.deps);
    await expect(sender.start()).rejects.toThrow("no seat");
    expect(sender.push(frame())).toBe(false);
  });

  it("says why a later note is refused, and tries again", async () => {
    const world = vexa({ cap: 50 });
    const sender = createSender(world.deps);
    await sender.start();
    world.refuse = Object.assign(new Error("You have too many bots running"), { status: 403 });
    await speak(sender, 60);
    expect(sender.state().trouble).toBe("You have too many bots running");
    world.refuse = null;
    await speak(sender, 30);
    expect(sender.state().trouble).toBeNull();
    await finish(sender);
    expect(world.read()).toEqual(everything());
  });

  it("keeps a bounded amount, and says when it can keep no more", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    world.online(false);
    for (let i = 0; i < MAX_KEPT; i++) expect(sender.push(frame())).toBe(true);
    expect(sender.push(frame())).toBe(false);
  });

  it("forgets what was not sent when asked to", async () => {
    const world = vexa();
    const sender = createSender(world.deps);
    await sender.start();
    await speak(sender, 5);
    world.online(false);
    await speak(sender, 5);
    sender.abandon();
    world.online(true);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(world.notes.size).toBe(1);
    expect(sender.state().waitingSec).toBe(0);
  });
});
