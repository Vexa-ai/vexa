/**
 * The one place that decides whether a piece of a meeting's sound may go on.
 *
 * Every frame of a meeting's capture is offered here. The transcription lane, the captured-signal tape and any
 * stream of single speakers read it from `onPass`, so what is stopped here reaches none of them. What does not
 * pass here is listed in README.md. The gate hands frames on itself instead of answering yes or no, because while one
 * person is left out it has to keep a frame for a moment before it can decide (person-filter.ts).
 *
 * As long as nobody is left out it passes everything, at once and unchanged, from when it is open until it is closed. A
 * meeting that has to be told first, or whose chat has to be readable first, starts `waiting`: what is offered then is
 * dropped, not kept for later, and so is a frame that began while it waited.
 *
 * One person is left out in one of two ways, and never both in one meeting. Where every frame says whose it is, by the
 * person's key (`leaveOut`): the others' sound goes on at once. Where only the page shows who speaks, by name
 * (`refuse`): a filter judges each frame. When a channel had a voice is noted there from the start.
 */
import { lengthMs } from './frame-time.js';
import { nameKey, type LeftOutSeconds, type MakePersonFilter, type Scan, type Why } from './person-filter.js';

export interface Frame {
  /** The capture's channel: a track, a participant or the one mix. */
  channel: number;
  /** Mono PCM. Shared by every consumer: read it, never write to it. */
  pcm: Float32Array;
  /** The capture's own stamp, epoch ms: when the frame began, but on the Google Meet page when it was full. */
  tsMs: number;
  name?: string;
  /** `platform`: the source says whose sound it is. `inferred`: the bot concluded it. */
  nameSource: 'platform' | 'inferred';
  /** Steady for one person in this meeting, when the source has such a key. */
  key?: string;
}

/** A person or a channel, by whatever the asker knows of it. */
export interface Who { key?: string; name?: string; channel?: number }

export type CloseReason = 'participant_refused' | 'permission_withdrawn' | 'notice_not_posted' | 'chat_not_readable';

export interface RefusalGate {
  offer(frame: Frame): void;
  /** Read the sound that may go on, as the very frame that was offered. Consumers are called in the order they
   *  subscribed. Returns the unsubscribe. */
  onPass(consumer: (frame: Frame) => void): () => void;
  /** Called at each refusal, when sound that passed so far may no longer be kept in memory or sent: drop what `isOut`
   *  names. On a closed gate the listener is called at once. */
  onRefusal(listener: () => void): () => void;
  /** Whether sound of this person or channel has to go. Once anybody is out, so is somebody the asker cannot name in
   *  the way that person was named, by key or by name. */
  isOut(who: Who): boolean;
  /** Leave out the one person with this key, whose frames all carry it (`Frame.key`). The others go on. */
  leaveOut(key: string): void;
  /** That person is back in: their sound passes from now on. */
  letBackIn(key: string): void;
  /** The meeting was told, or its chat can be read: sound that begins from now on passes. Does nothing once the gate is
   *  closed, or was open. */
  open(nowMs?: number): void;
  /** Leave this one person out for the rest of the meeting. False when that cannot be done safely: the capture does not
   *  tell people apart, or shows nobody or two of that name now. The caller then has to close the gate. */
  refuse(name: string, nowMs?: number): boolean;
  /** Who is on the page, and who of them is shown speaking. */
  shown(scan: Scan): void;
  /** Time went on (person-filter.ts). Called about once a second while one person can be left out. */
  tick(nowMs?: number): void;
  /** The page's capture numbers its channels from the beginning again. */
  captureRestarted(): void;
  /** What became of the sound since the first refusal of one person by name; undefined when there was none. */
  leftOut(): LeftOutSeconds | undefined;
  /** The counts that a measurement of the filter needs, as one log line without a name, where there are any. */
  measured(): string | undefined;
  /** Nothing passes any more in this meeting. The first reason stands. */
  closeAll(reason: CloseReason): void;
  readonly state: 'waiting' | 'open' | 'closed';
  readonly closedFor: CloseReason | undefined;
}

/** Call each one even when an earlier one throws; then throw the first error, as a direct call would. */
function callAll<A extends unknown[]>(called: Iterable<(...args: A) => void>, ...args: A): void {
  let failed = false, first: unknown;
  for (const call of [...called]) {
    try { call(...args); } catch (e) { if (!failed) { failed = true; first = e; } }
  }
  if (failed) throw first;
}

export interface RefusalGateOptions {
  /** Nothing passes before `open()`. */
  waiting?: boolean;
  /** The capture stamps a frame when it is full, not when it began. */
  stampedWhenFull?: boolean;
  /** The capture tells who is shown speaking (`shown`), so that one person can be left out. */
  onePersonAtATime?: {
    /** The filter that fits how this capture hands over sound. */
    filter: MakePersonFilter;
    /** A frame did not go on. */
    dropped?: (why: Why) => void;
  };
}

export function createRefusalGate({ waiting = false, stampedWhenFull = false, onePersonAtATime }: RefusalGateOptions = {}): RefusalGate {
  const consumers = new Set<(frame: Frame) => void>();
  const listeners = new Set<() => void>();
  /** Who is out by key (`leaveOut`), and who by name (`refuse`). */
  const keys = new Set<string>(), names = new Set<string>();
  const isKeyOut = (key?: string): boolean => keys.size > 0 && (!key || keys.has(key));
  let closedFor: CloseReason | undefined;
  let told = !waiting;
  let openedAtMs = -Infinity;
  const beganMs = ({ tsMs, pcm }: Frame): number => (stampedWhenFull ? tsMs - lengthMs(pcm) : tsMs);
  const filter = onePersonAtATime?.filter({
    out: names,
    release: (frame) => { if (!closedFor) callAll(consumers, frame); },
    dropped: (why) => onePersonAtATime.dropped?.(why),
  });

  return {
    offer(frame) {
      if (closedFor) return;
      const may = told && beganMs(frame) >= openedAtMs;
      if (filter && may && names.size) { filter.hold(frame); return; }
      filter?.hears(frame);           // also a frame that stops here: its channel is in use
      if (may && !isKeyOut(frame.key)) callAll(consumers, frame);
    },
    onPass(consumer) {
      consumers.add(consumer);
      return () => { consumers.delete(consumer); };
    },
    onRefusal(listener) {
      if (closedFor) { listener(); return () => {}; }
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    isOut: ({ key, name }) => closedFor !== undefined || isKeyOut(key)
      || (names.size > 0 && (!nameKey(name) || names.has(nameKey(name)))),
    leaveOut(key) {
      if (closedFor || keys.has(key)) return;
      keys.add(key);                  // before the listeners, as in closeAll
      callAll(listeners);
    },
    letBackIn(key) { keys.delete(key); },
    refuse(name, nowMs = Date.now()) {
      const key = nameKey(name);
      if (closedFor || names.has(key)) return true;
      if (!key || !filter?.sees(key, nowMs)) return false;
      names.add(key);                 // before the listeners, as in closeAll
      callAll(listeners);
      return true;
    },
    shown(scan) { if (!closedFor) filter?.scan(scan); },
    open(nowMs = Date.now()) {
      if (told) return;
      told = true;
      openedAtMs = nowMs;
    },
    tick(nowMs = Date.now()) { if (!closedFor) filter?.tick?.(nowMs); },
    captureRestarted() { if (!closedFor) filter?.restarted?.(); },
    measured: () => filter?.measured?.(),
    leftOut: () => (names.size ? filter?.seconds() : undefined),
    closeAll(reason) {
      if (closedFor) return;
      closedFor = reason;             // before the listeners: a frame offered meanwhile is stopped
      filter?.forget();
      callAll(listeners);
    },
    get state() { return closedFor ? 'closed' : told ? 'open' : 'waiting'; },
    get closedFor() { return closedFor; },
  };
}
