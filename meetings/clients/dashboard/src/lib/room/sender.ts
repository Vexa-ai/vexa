/**
 * Sends the frames of one recording to Vexa and loses none on the way.
 *
 * A lost connection is opened again and goes on from the last frame that arrived. One voice note holds a
 * limited time, so a long recording is sent as several notes, its parts: the next one starts before the
 * limit, or when a note ended by itself.
 *
 * That Vexa took a frame does not mean that the note's bot read it. So a part counts as written only when
 * its note ended after this sender's Stop. When it ended in any other way that no person asked for, the sound after the last text of it
 * is sent again as a part of its own. For that a frame is kept while the bot may turn out to be dead.
 */
import { encodeFrame, FRAMES_PER_SEC, type Frame } from "@/lib/room/framer";

export interface Note { id: string; nativeId: string }
/** `status` is the meeting's, or "deleted". */
export interface NoteState {
  status: string;
  reason?: string;
  /** Someone pressed Stop on the meeting, which the Stop of this sender does not do. The reason does not tell:
   *  a bot that its server restarts ends as "stopped" too. */
  stopRequested?: boolean;
}
export interface SocketLike {
  send: (data: string | ArrayBuffer) => void;
  close: () => void;
  onmessage: ((event: { data: unknown }) => void) | null;
  onclose: (() => void) | null;
}

export interface SenderDeps {
  createNote: () => Promise<Note>;
  openSocket: (nativeId: string) => SocketLike;
  noteState: (note: Note) => Promise<NoteState>;
  now: () => number;
  /** When the last text of an ended note was said, in the clock of the frames; null when it has none. */
  writtenUntil: (note: Note) => Promise<number | null>;
  /** Stops a note that this device opened and no longer wants. */
  stopNote: (note: Note) => Promise<void>;
  /** Something the page shows has changed. */
  onChange: () => void;
  /** Someone stopped or deleted the running part somewhere else; so many seconds of sound did not go out. */
  onStoppedElsewhere: (unsentSec: number) => void;
  /** A part ended by a Stop, and the last so many seconds may not be written down. */
  onUnconfirmed: (sec: number) => void;
}

const TICK_MS = 250;
/** Sent and not yet acknowledged: more than Vexa takes at once only fills the phone's network buffers. */
const WINDOW = 5 * FRAMES_PER_SEC;
/** Vexa answers a ping after it took all that was sent before it, so the answer confirms those frames. */
const PING_MS = 1_000;
const SILENT_MS = 12_000;
const CHECK_MS = 10_000;
const ENDING_CHECK_MS = 2_000;
const MAX_WAIT_MS = 15_000;
/** A bot at work this long is well. */
const STEADY_MS = 60_000;
/** Vexa may go on calling a note active for about five minutes after its bot died. */
const HOLD_MS = 10 * 60_000;
/** A bot told to end by its server still takes sound for some seconds, and is seen ended some seconds later. */
const RESTART_FRAMES = 30 * FRAMES_PER_SEC;
/** Loud sound without a text is common for a moment: a cough, a chair. */
const LOUD_FRAMES = 2 * FRAMES_PER_SEC;
/** Of sound that Vexa has not taken. About 58 MB. */
export const MAX_KEPT = 30 * 60 * FRAMES_PER_SEC;

/** Frame numbers count from the start of the recording. `end` is null for the range that still grows. */
interface Range { from: number; end: number | null }

interface Part {
  note: Note;
  first: number;
  sent: number;
  /** Vexa has every frame before this one. */
  acked: number;
  /** What `acked` becomes with each answer to a ping still on its way. */
  pings: number[];
  /** Vexa's count of the note's sound says how far it got. No longer so once frames of a lost connection
   *  may still arrive: they are counted as well as the copies sent again. */
  countable: boolean;
  /** What Vexa had when the note was seen active, for the last HOLD_MS. */
  seen: { at: number; acked: number }[];
  /** The bot has read every frame before this one. */
  read: number;
  /** The part ends before this frame; null while it is open. */
  end: number | null;
  /** New sound goes on after this part. Not so for one that sends again what another one left. */
  tail: boolean;
  startedAt: number;
  maxFrames: number | null;
  socket: SocketLike | null;
  ready: boolean;
  /** Stop went out on this connection. */
  stopSent: boolean;
  /** Stop went out on some connection, or Vexa ended the note at its limit. */
  stopTried: boolean;
  /** Vexa no longer takes sound for it. */
  gone: boolean;
  worked: boolean;
  heardAt: number;
  pingedAt: number;
  checkedAt: number;
  checking: boolean;
  /** How often the ended note was asked for its last text. */
  looks: number;
}

/** Nothing was said in it that would be missed. */
const still = (frame: Frame) => frame.pcm.every((sample) => Math.abs(sample) < 200);

const loud = (frame: Frame) => frame.pcm.some((sample) => Math.abs(sample) >= 600);

export function createSender(deps: SenderDeps) {
  let frames: Frame[] = [];
  let base = 0;
  let part: Part | null = null;
  /** Parts that got their Stop, until Vexa says how their notes ended. */
  let ending: Part[] = [];
  /** What no part has yet, in order. */
  let todo: Range[] = [{ from: 0, end: null }];
  let creating = false;
  let paused = false;
  let quiet = false;
  let finishing = false;
  let closed = false;
  let failures = 0;
  /** Parts in a row whose bot failed at once or soon. */
  let failed = 0;
  let retryAt = 0;
  let trouble: string | null = null;
  let timer: ReturnType<typeof setInterval> | null = null;
  let finished!: () => void;
  const done = new Promise<void>((resolve) => { finished = resolve; });

  const total = () => base + frames.length;
  const left = ({ from, end }: Range) => (end ?? total()) - from;
  /** Frames that only this device has. */
  const waiting = () => todo.reduce((sum, range) => sum + left(range), 0) + (part ? (part.tail ? total() : part.end!) - part.acked : 0);
  const trim = () => {
    const keep = Math.min(total(), ...todo.map((range) => range.from), ...[...ending, ...(part ? [part] : [])].map((p) => p.read));
    if (keep > base) { frames = frames.slice(keep - base); base = keep; }
  };
  const wait = () => {
    retryAt = deps.now() + Math.min(500 * 2 ** failures, MAX_WAIT_MS);
    failures++;
  };
  const close = () => {
    closed = true;
    if (timer) clearInterval(timer);
    drop();
    part = null;
    ending = [];
    frames = [];
    todo = [];
    base = 0;
    finished();
    deps.onChange();
  };
  /** After every change of who has what. */
  const settle = () => {
    todo = todo.filter((range) => range.end === null || left(range) > 0);
    trim();
    if (finishing && !part && !creating && !ending.length && !todo.some((range) => left(range) > 0)) close();
  };

  function drop() {
    if (!part) return;
    const { socket } = part;
    part.socket = null;
    part.ready = false;
    if (!socket) return;
    socket.onmessage = socket.onclose = null;
    try { socket.close(); } catch { /* it is closed */ }
  }

  /** Vexa takes no more for this part: it has the frames before `at`, and the bot is still to finish them. */
  function retire(p: Part, at: number) {
    drop();
    part = null;
    if (p.tail) todo.push({ from: at, end: null });
    else todo.unshift({ from: at, end: p.end });
    p.end = p.acked = at;
    p.stopTried = true;
    p.checkedAt = deps.now();
    ending.push(p);
    settle();
  }

  /** The note ended and its bot wrote nothing from `next` on. */
  function again(p: Part, next: number) {
    if (p === part) {
      drop();
      part = null;
      if (p.tail) todo.push({ from: next, end: null });
      else todo.unshift({ from: next, end: p.end });
    } else {
      ending = ending.filter((other) => other !== p);
      if (next < p.end!) {
        todo.unshift({ from: next, end: p.end });
        // It is older than what is being sent now, and goes first.
        if (part?.tail && part.end === null) part.end = Math.min(total(), part.sent + WINDOW);
      }
    }
    settle();
  }

  async function open(range: Range): Promise<void> {
    creating = true;
    try {
      const note = await deps.createNote();
      if (closed) return void deps.stopNote(note).catch(() => {});
      const now = deps.now();
      const { from } = range;
      todo = todo.filter((other) => other !== range);
      part = {
        note, first: from, sent: from, acked: from, pings: [], countable: true, seen: [], read: from,
        end: range.end ?? (finishing ? total() : null), tail: range.end === null,
        startedAt: now, maxFrames: null, socket: null, ready: false, stopSent: false, stopTried: false,
        gone: false, worked: false, heardAt: now, pingedAt: now, checkedAt: now, checking: false, looks: 0,
      };
      if (!failed) trouble = null;
      connect(part);
    } finally {
      creating = false;
    }
  }

  function connect(p: Part) {
    const socket = deps.openSocket(p.note.nativeId);
    p.socket = socket;
    p.ready = false;
    p.pings = [];
    p.heardAt = p.pingedAt = deps.now();
    socket.onclose = () => {
      if (p.socket !== socket) return;
      drop();
      wait();
      deps.onChange();
    };
    socket.onmessage = ({ data }) => {
      if (p.socket !== socket || typeof data !== "string") return;
      p.heardAt = deps.now();
      const message = JSON.parse(data) as { type?: string; error?: string; received_sec?: number; max_duration_sec?: number };
      if (message.type === "ready") {
        p.ready = true;
        p.maxFrames = (message.max_duration_sec ?? 0) * FRAMES_PER_SEC || null;
        if (p.countable) {
          p.acked = Math.min(p.sent, Math.max(p.acked, p.first + Math.floor((message.received_sec ?? 0) * FRAMES_PER_SEC)));
          p.countable = p.acked === p.sent;
        }
        p.sent = p.acked;
        p.stopSent = false;
        failures = 0;
        if (!failed) trouble = null;
      } else if (message.type === "pong") {
        p.acked = p.pings.shift() ?? p.acked;
      } else if (message.type === "stopped") {
        retire(p, p.sent);
      } else if (message.type === "error") {
        if (message.error === "max_duration") retire(p, p.acked);
        else if (message.error === "not_found") {
          p.gone = true;
          p.checkedAt = 0;
          drop();
        } else if (["missing_api_key", "invalid_api_key", "insufficient_scope"].includes(message.error ?? "")) {
          trouble = "Your sign-in is not accepted any more. Sign in again in another tab.";
        }
      }
      deps.onChange();
      step();
    };
  }

  /** A note whose bot has ended still takes sound on an open connection, and nobody reads it. So ask. */
  async function check(p: Part) {
    const here = () => !closed && (part === p || ending.includes(p));
    p.checking = true;
    p.checkedAt = deps.now();
    const { acked } = p;
    try {
      const { status, reason, stopRequested } = await deps.noteState(p.note);
      if (!here()) return;
      const now = deps.now();
      if (status === "deleted" || (stopRequested && !(p.stopTried && finishing))) {
        const unsentSec = waiting() / FRAMES_PER_SEC;
        if (part && part !== p) void deps.stopNote(part.note).catch(() => {});
        close();
        deps.onStoppedElsewhere(unsentSec);
      } else if (status === "completed" && reason === "stopped" && p.stopTried) {
        // The bot read up to the Stop, which came after every frame of the part, unless a restart of its server
        // ended it just before: that says "stopped" too. Much loud sound after the last text tells of it.
        const until = await deps.writtenUntil(p.note);
        if (!here()) return;
        const first = Math.min(p.end!, Math.max(p.read, p.acked - RESTART_FRAMES));
        const unwritten = frames.slice(first - base, p.end! - base).filter((frame) => loud(frame) && (until === null || frame.at >= until));
        // The last text may still be on its way.
        if (unwritten.length >= LOUD_FRAMES && ++p.looks < 3) return;
        const from = unwritten.length >= LOUD_FRAMES ? Math.min(p.acked, base + frames.indexOf(unwritten[0])) : p.acked;
        if (p.end! > from) deps.onUnconfirmed((p.end! - from) / FRAMES_PER_SEC);
        again(p, p.end!);
      } else if (status === "active") {
        p.worked = true;
        trouble = null;
        p.seen.push({ at: now, acked });
        if (now - p.seen[0].at >= STEADY_MS) failed = 0;
        while (p.seen.length > 1 && now - p.seen[1].at >= HOLD_MS) p.seen.shift();
        if (now - p.seen[0].at >= HOLD_MS) p.read = Math.max(p.read, p.seen[0].acked);
        trim();
      } else if (["completed", "failed"].includes(status)) {
        const until = await deps.writtenUntil(p.note);
        if (!here()) return;
        let next = p.read;
        while (next < p.sent && ((until !== null && frames[next - base].at < until) || still(frames[next - base]))) next++;
        if (status === "failed") {
          if (!p.worked) trouble = "Vexa could not start writing this down. Trying again.";
          retryAt = now + Math.min(5_000 * 2 ** failed++, 60_000);
        }
        again(p, next);
      }
      deps.onChange();
    } catch { /* no answer: ask again */ } finally {
      p.checking = false;
    }
  }

  function limit(p: Part) {
    if (p.end !== null || !p.maxFrames) return;
    const age = ((deps.now() - p.startedAt) / 1000) * FRAMES_PER_SEC;
    const most = Math.floor(p.maxFrames * 0.98);
    if (total() - p.first >= most) p.end = p.first + most;
    // Sound that is still waiting goes into the next part: this one has no time left to take it.
    if (age > most || (age > p.maxFrames * 0.95 && (quiet || paused))) p.end = Math.min(p.end ?? total(), p.sent + WINDOW);
  }

  function step() {
    if (closed) return;
    const now = deps.now();
    for (const p of ending) if (!p.checking && now - p.checkedAt >= ENDING_CHECK_MS) void check(p);
    if (!part) {
      const next = todo.find((range) => left(range) > 0) ?? (finishing || paused ? undefined : todo[0]);
      if (next && !creating && now >= retryAt) {
        void open(next).then(deps.onChange, (error: Error & { status?: number }) => {
          // Refused, not unreachable: say why. It may pass, as a limit on running bots does.
          trouble = error.status ? error.message : null;
          wait();
          deps.onChange();
        });
      }
      return;
    }
    const p = part;
    if (!p.checking && now - p.checkedAt >= (p.gone ? 2_000 : CHECK_MS)) void check(p);
    if (p.gone) return;
    if (!p.socket) {
      if (now >= retryAt) connect(p);
      return;
    }
    if (now - p.heardAt > SILENT_MS) {
      drop();
      wait();
      deps.onChange();
      return;
    }
    if (!p.ready) return;
    limit(p);
    const { socket } = p;
    while (!p.stopSent && p.sent < Math.min(total(), p.end ?? Infinity) && p.sent - p.acked < WINDOW) {
      socket.send(encodeFrame(frames[p.sent - base]));
      p.sent++;
    }
    if (!p.stopSent && p.end !== null && p.sent >= p.end) {
      socket.send(JSON.stringify({ type: "stop" }));
      p.stopSent = p.stopTried = true;
    }
    if (now - p.pingedAt >= PING_MS) {
      p.pingedAt = now;
      p.pings.push(p.sent);
      socket.send(JSON.stringify({ type: "ping" }));
    }
  }

  return {
    /** Starts the first part. Rejects when Vexa refuses it: nothing is recorded then. */
    async start() {
      try {
        await open(todo[0]);
      } catch (error) {
        close();
        throw error;
      }
      if (!closed) timer = setInterval(step, TICK_MS);
    },
    /** False when no more can be kept. */
    push(frame: Frame): boolean {
      if (closed || finishing || waiting() >= MAX_KEPT) return false;
      frames.push(frame);
      quiet = !loud(frame);
      return true;
    },
    pause(value: boolean) { paused = value; },
    /** The network is back, or the page is in front again: do not wait longer. */
    hurry() { retryAt = 0; step(); },
    /** No more sound comes. Resolves when all of it is written down. */
    finish(): Promise<void> {
      finishing = true;
      if (part && part.end === null) part.end = total();
      settle();
      step();
      return done;
    },
    /** Forget what was not sent. */
    abandon() {
      if (closed) return;
      // A Stop on a socket that closes at once may get lost on the way, so it is also asked for by a request.
      if (part?.ready && !part.stopSent) part.socket?.send(JSON.stringify({ type: "stop" }));
      if (part) void deps.stopNote(part.note).catch(() => {});
      close();
    },
    state: () => ({
      connected: !!part?.ready,
      trouble,
      /** Seconds of sound that only this phone has. */
      waitingSec: waiting() / FRAMES_PER_SEC,
    }),
  };
}
export type Sender = ReturnType<typeof createSender>;
