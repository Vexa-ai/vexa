/**
 * The call's audio source: one transcript channel per participant for the whole call, and the
 * decision that the call has ended because its people left.
 *
 * | What happened | The call ends |
 * |---|---|
 * | the last person pressed Leave | after `LEAVE_GRACE_MS` (or the empty grace, if shorter) |
 * | the last connection dropped | after `emptyGraceMs`, unless someone comes back |
 * | nobody ever joined | after `firstJoinTimeoutMs` |
 * | the room is gone | at once |
 */
import { TARGET_RATE, isDigitalSilence, toMono16k } from './audio.js';
import type { CallParticipant, CallRoom, CallRoomHandlers } from './room.js';

/** What the transcript appends to a person's name for the sound of a screen they share. That
 *  sound is its own channel, so its words never mix with the person's own. */
export const SHARED_SCREEN_SUFFIX = ' (shared screen)';

/** A pressed Leave ends the call this soon: long enough to undo a misclick. */
export const LEAVE_GRACE_MS = 3000;

export interface CallSource {
  /** Connect to the room; start the first-join timer if nobody is there. */
  start(): Promise<void>;
  /** Leave the room. Nothing is fed or reported after this. */
  stop(): Promise<void>;
  stats(): { participants: number; speakers: Record<string, SpeakerStats>; ended: boolean };
}

export interface CallSourceOptions {
  room: CallRoom;
  /** One frame for the lane: its channel, the speaker's name, mono 16 kHz samples, the time it
   *  arrived (the room delivers in real time), and the participant it belongs to. */
  feed: (channel: number, name: string, pcm: Float32Array, tsMs: number, identity: string) => void;
  /** A participant asked to be left out of the transcript, or back in. */
  onChoice?: (identity: string, out: boolean) => void;
  /** The room emptied or never filled. Called once. */
  onEmpty: (why: 'everyone_left' | 'nobody_joined' | 'room_closed') => void;
  /** How long an empty room is given for someone to come back. */
  emptyGraceMs: number;
  /** How long the listener waits for the first participant. */
  firstJoinTimeoutMs: number;
  log?: (m: string) => void;
  now?: () => number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (t: unknown) => void;
}

export interface SpeakerStats {
  channel: number;
  name: string;
  frames: number;
  audioSeconds: number;
  silentFrames: number;
}

export function createCallSource(opts: CallSourceOptions): CallSource {
  const now = opts.now ?? Date.now;
  const setTimer = opts.setTimer ?? ((fn: () => void, ms: number) => setTimeout(fn, ms));
  const clearTimer = opts.clearTimer ?? ((t: unknown) => clearTimeout(t as ReturnType<typeof setTimeout>));
  const log = opts.log ?? (() => { /* quiet */ });
  const channels = new Map<string, SpeakerStats>();
  const present = new Set<string>();
  let everJoined = false;
  let ended = false;
  let stopped = false;
  let timer: unknown = null;

  const end = (why: 'everyone_left' | 'nobody_joined' | 'room_closed') => {
    if (ended || stopped) return;
    ended = true;
    log(`[bot] call: ending (${why})`);
    opts.onEmpty(why);
  };
  const arm = (ms: number, why: 'everyone_left' | 'nobody_joined') => {
    if (timer !== null) clearTimer(timer);
    timer = setTimer(() => { timer = null; if (present.size === 0) end(why); }, ms);
  };
  const disarm = () => { if (timer !== null) { clearTimer(timer); timer = null; } };

  // One channel per participant microphone, and one more per participant's shared-screen audio.
  const channelOf = (p: CallParticipant): SpeakerStats => {
    const screen = p.source === 'screen_share_audio';
    const key = screen ? `${p.identity}#screen` : p.identity;
    const label = (n: string) => (screen ? `${n}${SHARED_SCREEN_SUFFIX}` : n);
    let s = channels.get(key);
    if (!s) {
      s = { channel: channels.size, name: label(p.name || p.identity), frames: 0, audioSeconds: 0, silentFrames: 0 };
      channels.set(key, s);
      log(`[bot] call: ${screen ? 'a shared screen' : 'a participant'} on channel ${s.channel}`);
    } else if (p.name && label(p.name) !== s.name) {
      s.name = label(p.name);
    }
    return s;
  };

  const handlers: CallRoomHandlers = {
    participantJoined(p) {
      if (ended) return;
      present.add(p.identity);
      everJoined = true;
      channelOf(p);
      disarm();
    },
    participantLeft(p) {
      present.delete(p.identity);
      if (present.size === 0 && !ended) arm(p.left === 'leave' ? Math.min(LEAVE_GRACE_MS, opts.emptyGraceMs) : opts.emptyGraceMs, 'everyone_left');
    },
    participantChose(p, out) {
      if (!stopped) opts.onChoice?.(p.identity, out);
    },
    audio(p, frame) {
      if (ended || stopped) return;
      const s = channelOf(p);
      if (isDigitalSilence(frame)) { s.silentFrames++; return; }
      const pcm = toMono16k(frame);
      if (pcm.length === 0) return;
      s.frames++;
      s.audioSeconds += pcm.length / TARGET_RATE;
      // The listener stamps each frame as it arrives: the room delivers in real time.
      opts.feed(s.channel, s.name, pcm, now(), p.identity);
    },
    disconnected(reason) {
      log(`[bot] call: room disconnected (${reason})`);
      end('room_closed');
    },
  };

  return {
    async start() {
      await opts.room.connect(handlers);
      // Stopped while it was connecting: the stop's leave came too early to take, so the room is left now.
      if (stopped) { await opts.room.disconnect().catch(() => { /* best-effort */ }); return; }
      if (!everJoined) arm(opts.firstJoinTimeoutMs, 'nobody_joined');
    },
    async stop() {
      stopped = true;
      disarm();
      await opts.room.disconnect().catch(() => { /* best-effort */ });
    },
    stats() {
      return { participants: present.size, speakers: Object.fromEntries(channels), ended };
    },
  };
}
