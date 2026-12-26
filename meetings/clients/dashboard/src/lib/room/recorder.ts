/**
 * The recording of a room with this device's microphone. One per tab, kept outside the pages: it
 * goes on while the person looks at another page of the dashboard, which then says so.
 */
import { create } from "zustand";
import { withBasePath } from "@/lib/base-path";
import { VexaAPIError, vexaAPI } from "@/lib/api";
import { openLiveSocket } from "@/lib/live-socket";
import { createFramer, FRAMES_PER_SEC, loudness, type Chunk } from "@/lib/room/framer";
import { openMicrophone } from "@/lib/room/microphone";
import { createSender, type Note, type Sender, type SocketLike } from "@/lib/room/sender";
import { readSwitch, withdrawVoices } from "@/lib/room/voices";
import { useAuthStore } from "@/stores/auth-store";

export type Phase = "idle" | "starting" | "recording" | "paused" | "finishing" | "done";

export interface RoomRecording {
  phase: Phase;
  startedAt: number;
  /** Seconds of sound heard. */
  heardSec: number;
  /** Seconds of it that were loud enough to be speech. */
  loudSec: number;
  parts: Note[];
  /** Times in which this device heard nothing though it was recording. */
  missed: { from: number; to: number }[];
  /** Seconds that were sent at the end of a part and that Vexa never confirmed. */
  unconfirmedSec: number;
  /** Sound comes from the microphone now. */
  hearing: boolean;
  level: number;
  connected: boolean;
  waitingSec: number;
  /** Why the sound does not arrive at Vexa now. */
  trouble: string | null;
  /** Why the recording paused, ended or did not start. */
  problem: string | null;
  /** The screen is kept from locking. */
  awake: boolean;
  /** Someone in the room said no: whether what was written down is deleted. */
  refused: null | "kept" | "deleting" | "deleted" | "failed";
  /** Someone said no to voices: no part of this recording shows them. */
  voicesWithdrawn: boolean;
  /** Vexa took the deletion and does it itself once the recording has stopped. */
  deleteLater: boolean;
}

const IDLE: RoomRecording = {
  phase: "idle", startedAt: 0, heardSec: 0, loudSec: 0, parts: [], missed: [], hearing: true, level: 0,
  connected: false, waitingSec: 0, trouble: null, problem: null, awake: false,
  unconfirmedSec: 0, refused: null, voicesWithdrawn: false, deleteLater: false,
};
export const useRoomRecording = create<RoomRecording>()(() => IDLE);
const set = useRoomRecording.setState;
const get = useRoomRecording.getState;

export const isOpen = (phase: Phase) => ["starting", "recording", "paused", "finishing"].includes(phase);

/** No sound for this long means the microphone was taken away. */
const DEAF_MS = 3_000;
const REOPEN_MS = 5_000;
/** Speech across a table is louder than this; a quiet room is not. */
const LOUD = 0.01;
/** After this long without the microphone, or without speech, other people may be in the room, who were
 *  told nothing. Recording goes on only when someone presses Resume. */
const AWAY_MS = 5 * 60_000;
const QUIET_MS = 15 * 60_000;
/** A recording ends by itself after this long: nobody should find a phone still writing down a room hours later. */
export const LONGEST_MS = 4 * 60 * 60_000;

/** The sign-in form and the server spell the id differently: as text and as a number. */
const idOf = (user: { id?: unknown } | null | undefined) => (user?.id === undefined ? undefined : String(user.id));
const userId = () => idOf(useAuthStore.getState().user);

/** What the page reads when it is opened after the browser closed it in the middle of a recording. No sound and no words. */
const TRACE = "vexa-room-recording";
export interface Trace { owner: string; startedAt: number; at: number; waitingSec: number }

export function readTrace(): Trace | null {
  try {
    const trace = JSON.parse(localStorage.getItem(TRACE) ?? "null") as Trace | null;
    return trace && trace.owner === userId() ? trace : null;
  } catch {
    return null;
  }
}
export function clearTrace() {
  try { localStorage.removeItem(TRACE); } catch { /* private window */ }
}

interface Session {
  owner: string;
  sender: Sender;
  framer: ReturnType<typeof createFramer>;
  /** Closes the microphone, also one that is still opening. */
  mic: AbortController;
  frames: number;
  /** The last chunk from the microphone, silence of a muted one too. */
  heardAt: number;
  /** The last sound that was not a muted microphone's. */
  soundAt: number;
  loudAt: number;
  openedAt: number;
  full: boolean;
  timer: ReturnType<typeof setInterval>;
  lock: { release: () => Promise<void> } | null;
}
let session: Session | null = null;
/** Whose the recording is that the page shows, also after it ended. */
let owner: string | undefined;

function openSocket(nativeId: string): SocketLike {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  // Without a key: the dashboard's server adds it on the way.
  return openLiveSocket(`${scheme}://${location.host}${withBasePath(`/voice-notes/${encodeURIComponent(nativeId)}/stream`)}`, null) as SocketLike;
}

/** Another person may have signed in in another tab: what was heard here is not for their account. */
async function sameOwner(owner: string): Promise<boolean> {
  const response = await fetch(withBasePath("/api/auth/me"));
  if (response.status === 401) return false;
  if (!response.ok) throw new Error("no answer");
  return idOf(((await response.json()) as { user?: { id?: unknown } }).user) === owner;
}

const SWITCHED_OFF = "Recording a room is switched off for your account. Nothing more is recorded.";

async function createNote(owner: string, wanted: () => boolean): Promise<Note> {
  if (!(await sameOwner(owner))) throw new VexaAPIError("You are not signed in as the person who started this recording.", 401);
  // Asked anew for every part: switched off in another tab, it records no more here either.
  if (!(await readSwitch())) {
    if (wanted() && get().parts.length) setTimeout(() => discardUnsent(SWITCHED_OFF), 0);
    throw new VexaAPIError(SWITCHED_OFF, 403);
  }
  const meeting = await vexaAPI.createVoiceNote("Room");
  const note = { id: meeting.id, nativeId: meeting.platform_specific_id };
  // Seen in the list of meetings too: a room recording is a beta.
  const at = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  void vexaAPI.updateMeetingData("voice_note", note.nativeId, note.id, { name: `Room recording (beta), ${at}` }).catch(() => {});
  if (wanted()) set({ parts: [...get().parts, note] });
  else void dropStray(owner, note);
  return note;
}

/** A part made after its recording ended: no sound reached it, and nothing of it stays in the list of meetings. */
async function dropStray(whose: string, { id, nativeId }: Note): Promise<void> {
  await vexaAPI.stopBot("voice_note", nativeId).catch(() => {});
  for (let left = DELETE_TRIES; left > 0; left--) {
    try {
      if (!(await sameOwner(whose))) return;
      await vexaAPI.deleteMeeting("voice_note", nativeId, id);
      return;
    } catch (error) {
      if (error instanceof VexaAPIError && [404, 410].includes(error.status)) return;
    }
    await new Promise((again) => setTimeout(again, DELETE_AGAIN_MS));
  }
}

async function noteState({ id }: Note) {
  try {
    const { status, data } = await vexaAPI.getMeeting(id);
    return {
      status: data?.redacted ? "deleted" : status,
      reason: data?.completion_reason as string | undefined,
      stopRequested: status === "stopping" || data?.stop_requested === true,
    };
  } catch (error) {
    if (error instanceof VexaAPIError && [404, 410].includes(error.status)) return { status: "deleted" };
    throw error;
  }
}

async function writtenUntil({ id, nativeId }: Note): Promise<number | null> {
  const { segments } = await vexaAPI.getMeetingWithTranscripts("voice_note", nativeId, id);
  return segments.length ? Math.max(...segments.map((segment) => Date.parse(segment.absolute_end_time))) : null;
}

/** False when it was closed before it was open. */
async function openMic(s: Session): Promise<boolean> {
  s.mic.abort();
  const mic = s.mic = new AbortController();
  s.openedAt = Date.now();
  await openMicrophone((chunk) => { if (!mic.signal.aborted) hear(s, chunk); }, mic.signal);
  return !mic.signal.aborted;
}

function closeMic(s: Session) {
  s.mic.abort();
  s.framer.end(Date.now());
}

/** Pauses when the people in the room may be others than those who were told. */
function rest(s: Session): boolean {
  if (get().phase !== "recording") return false;
  const now = Date.now();
  if (now - s.soundAt > AWAY_MS) pauseRecording("This phone heard nothing for a while, so the recording is paused. Tell everyone in the room again before you press Resume.");
  else if (now - s.loudAt > QUIET_MS) pauseRecording("Nobody spoke for 15 minutes, so the recording is paused. Tell everyone in the room again before you press Resume.");
  return get().phase === "paused";
}

function hear(s: Session, chunk: Chunk) {
  if (rest(s)) return;
  s.heardAt = Date.now();
  s.framer.push(chunk);
  const muted = s.framer.muted(chunk.at);
  if (!muted) s.soundAt = s.heardAt;
  const level = loudness(chunk.pcm);
  if (level > LOUD) s.loudAt = s.heardAt;
  const loudSec = get().loudSec + (level > LOUD ? chunk.pcm.length / chunk.rate : 0);
  set({ hearing: !muted, level, loudSec, heardSec: s.frames / FRAMES_PER_SEC });
}

async function keepAwake(s: Session) {
  try {
    const lock = await navigator.wakeLock.request("screen");
    if (session !== s || get().phase !== "recording") return void lock.release();
    s.lock = lock;
    set({ awake: true });
    lock.addEventListener("release", () => { if (s.lock === lock) { s.lock = null; set({ awake: false }); } });
  } catch {
    set({ awake: false });
  }
}

function look(s: Session) {
  const now = Date.now();
  if (["recording", "paused"].includes(get().phase) && now - get().startedAt > LONGEST_MS) {
    const { startedAt } = get();
    // Said beside what the stop itself had to say, such as seconds that were thrown away.
    void stopRecording().then(() => {
      if (get().startedAt !== startedAt) return;
      set({ problem: ["The recording ended by itself after four hours.", get().problem].filter(Boolean).join(" ") });
    });
    return;
  }
  set(s.sender.state());
  if (!rest(s) && get().phase === "recording") {
    const deaf = now - s.heardAt > DEAF_MS;
    if (deaf || s.framer.muted(now)) {
      set({ hearing: false, level: 0 });
      // A microphone taken by a call does not come back by itself on every phone. Ask for it anew.
      if (document.visibilityState === "visible" && now - s.openedAt > REOPEN_MS) void openMic(s).catch(() => {});
    }
  }
  try {
    localStorage.setItem(TRACE, JSON.stringify({ owner: s.owner, startedAt: get().startedAt, at: now, waitingSec: get().waitingSec } satisfies Trace));
  } catch { /* private window */ }
}

const onVisible = () => {
  if (!session || document.visibilityState !== "visible") return;
  session.sender.hurry();
  session.openedAt = 0;
  look(session);
  if (get().phase === "recording" && !session.lock) void keepAwake(session);
};
const onOnline = () => session?.sender.hurry();
const onLeave = (event: BeforeUnloadEvent) => event.preventDefault();

function listen(on: boolean) {
  const change = on ? "addEventListener" : "removeEventListener";
  document[change]("visibilitychange", onVisible);
  window[change]("online", onOnline);
  window[change]("beforeunload", onLeave as EventListener);
}

/** Everything is over: with a reason when it was not the person's Stop here. */
function end(s: Session, problem: string | null) {
  if (session !== s) return;
  session = null;
  clearInterval(s.timer);
  s.mic.abort();
  void s.lock?.release().catch(() => {});
  listen(false);
  clearTrace();
  set({ phase: get().parts.length ? "done" : "idle", problem, connected: false, waitingSec: 0, trouble: null, level: 0, awake: false });
}

/** Call it from the tap. */
export async function startRecording(): Promise<void> {
  const me = userId();
  if (session || !me) return;
  owner = me;
  const startedAt = Date.now();
  set({ ...IDLE, phase: "starting", startedAt });
  const s: Session = {
    owner: me, mic: new AbortController(), frames: 0, full: false, lock: null,
    heardAt: startedAt, soundAt: startedAt, loudAt: startedAt, openedAt: startedAt,
    sender: createSender({
      createNote: () => createNote(me, () => session === s),
      stopNote: ({ nativeId }) => vexaAPI.stopBot("voice_note", nativeId),
      openSocket, noteState, writtenUntil, now: Date.now,
      onChange: () => { if (session === s) set(s.sender.state()); },
      onStoppedElsewhere: (unsentSec) => end(s, ["This recording was stopped from another place.", gone(unsentSec)].join(" ").trim()),
      onUnconfirmed: (sec) => set({ unconfirmedSec: get().unconfirmedSec + sec }),
    }),
    framer: createFramer({
      frame: (frame) => {
        if (s.sender.push(frame)) { s.frames++; s.full = false; return; }
        const { missed } = get();
        const to = frame.at + 1000 / FRAMES_PER_SEC;
        set({ missed: s.full ? [...missed.slice(0, -1), { ...missed[missed.length - 1], to }] : [...missed, { from: frame.at, to }] });
        s.full = true;
      },
      gap: (from, to) => { s.full = false; set({ missed: [...get().missed, { from, to }] }); },
    }),
    timer: setInterval(() => look(s), 1_000),
  };
  session = s;
  listen(true);
  try {
    if (!(await openMic(s))) return;
  } catch {
    return end(s, "The microphone is not allowed. Allow it for this page in the browser's settings, then try again.");
  }
  try {
    await s.sender.start();
  } catch (error) {
    return end(s, error instanceof VexaAPIError ? error.message : "Vexa cannot be reached. Nothing is being recorded.");
  }
  if (session !== s || get().phase !== "starting") return;
  set({ phase: "recording" });
  void keepAwake(s);
}

/** The microphone is closed while paused, so the phone shows that it does not listen. */
export function pauseRecording(problem: string | null = null) {
  if (!session || !["recording", "paused"].includes(get().phase)) return;
  closeMic(session);
  session.sender.pause(true);
  void session.lock?.release().catch(() => {});
  set({ phase: "paused", level: 0, problem });
}

/** Call it from the tap. */
export async function resumeRecording(): Promise<void> {
  const s = session;
  if (!s || get().phase !== "paused") return;
  try {
    if (!(await openMic(s))) return;
  } catch {
    set({ problem: "The microphone is not allowed. Allow it for this page, then press Resume." });
    return;
  }
  s.heardAt = s.soundAt = s.loudAt = Date.now();
  s.sender.pause(false);
  set({ phase: "recording", hearing: true, problem: null });
  void keepAwake(s);
}

/** The microphone closes at once; what was heard is still sent and written down. */
export async function stopRecording(): Promise<void> {
  const s = session;
  if (get().phase === "starting") return discardUnsent();
  if (!s || !["recording", "paused"].includes(get().phase)) return;
  closeMic(s);
  void s.lock?.release().catch(() => {});
  set({ phase: "finishing", level: 0 });
  await s.sender.finish();
  end(s, null);
}

const gone = (sec: number) => (sec >= 1 ? `The last ${Math.round(sec)} seconds were not sent and are gone.` : "");

/** Give up what was not sent yet. */
export function discardUnsent(problem: string | null = null) {
  const s = session;
  if (!s) return;
  const { waitingSec } = s.sender.state();
  s.sender.abandon();
  end(s, [problem, gone(waitingSec)].filter(Boolean).join(" ") || null);
}

/** Someone in the room said no. One microphone hears everybody, so it ends for all, at once. */
export function refuseRecording() {
  if (!session) return;
  discardUnsent();
  const { parts } = get();
  if (parts.length) set({ refused: "kept", problem: null });
  void withdrawAllVoices(parts);
}

const WITHDRAW_TRIES = 5;

/** No voices are told apart in these parts, and labels already made are removed. True when Vexa took it for all. */
export async function withdrawAllVoices(parts: Note[]): Promise<boolean> {
  const all = await Promise.all(parts.map(async ({ id, nativeId }) => {
    for (let left = WITHDRAW_TRIES; left > 0; left--) {
      try {
        await withdrawVoices({ id, nativeId });
        return true;
      } catch (error) {
        // The meeting is gone, so nothing is left to label; any other 404 means nothing took the «no».
        if (error instanceof VexaAPIError && error.status === 404 && (error as { reason?: string }).reason === "not_found") return true;
      }
      await new Promise((again) => setTimeout(again, DELETE_AGAIN_MS));
    }
    return false;
  }));
  const ok = all.every(Boolean);
  if (ok && parts.length && get().parts[0]?.id === parts[0].id) set({ voicesWithdrawn: true });
  return ok;
}

const DELETE_AGAIN_MS = 3_000;
const DELETE_TRIES = 60;

/** Deletes every part. Vexa deletes a meeting only after it ended, so this asks until it has. */
export async function deleteRefused(): Promise<void> {
  const { refused, startedAt, parts } = get();
  if (refused !== "kept" && refused !== "failed") return;
  const whose = owner!;
  set({ refused: "deleting" });
  const all = await Promise.all(parts.map(async ({ id, nativeId }) => {
    // The first Stop may have met a dead network.
    await vexaAPI.stopBot("voice_note", nativeId).catch(() => {});
    for (let left = DELETE_TRIES; left > 0; left--) {
      try {
        // For another person Vexa answers that there is no such meeting, and it would seem deleted.
        if (!(await sameOwner(whose))) return false;
        // A 202: Vexa deletes it itself once the note has stopped.
        return (await vexaAPI.deleteMeeting("voice_note", nativeId, id)) ? "now" : "later";
      } catch (error) {
        if (error instanceof VexaAPIError && [404, 410].includes(error.status)) return "now";
      }
      await new Promise((again) => setTimeout(again, DELETE_AGAIN_MS));
    }
    return false;
  }));
  if (get().startedAt === startedAt) {
    set({ refused: all.every(Boolean) ? "deleted" : "failed", deleteLater: all.includes("later") });
  }
}

export function newRecording() {
  if (!session) set(IDLE);
}

// What this phone still holds is sent for the person who recorded it and for nobody else.
useAuthStore.subscribe(({ user, didLogout }) => {
  if (!owner || idOf(user) === owner) return;
  if (user || didLogout) {
    discardUnsent();
    owner = undefined;
    set(IDLE);
  } else if (!session) return;
  else if (get().phase === "starting") discardUnsent("Your sign-in ended, so nothing is being recorded.");
  else pauseRecording("Your sign-in ended, so the recording is paused.");
});
