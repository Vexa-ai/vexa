/**
 * The one place that decides whether a piece of a meeting's sound may go on.
 *
 * Every frame of a meeting's capture is offered here. The transcription lane, the captured-signal tape and any
 * stream of single speakers read it from `onPass`, so what is stopped here reaches none of them. What does not
 * pass here is listed in README.md. The gate hands frames on itself instead of answering yes or no, because a later
 * version has to keep a frame for a moment before it can decide.
 *
 * It passes everything, at once and unchanged, from when it is open until it is closed, but for the sound of a person
 * who is left out. That needs a source whose every frame says whose it is. A meeting that has to be told
 * first starts `waiting`: what is offered then is dropped, not kept for later.
 */
export interface Frame {
  /** The capture's channel: a track, a participant or the one mix. */
  channel: number;
  /** Mono PCM. Shared by every consumer: read it, never write to it. */
  pcm: Float32Array;
  /** Start of the frame, epoch ms. */
  tsMs: number;
  name?: string;
  /** `platform`: the source says whose sound it is. `inferred`: the bot concluded it. */
  nameSource: 'platform' | 'inferred';
  /** Steady for one person in this meeting, when the source has such a key. */
  key?: string;
}

/** A person or a channel, by whatever the asker knows of it. */
export interface Who { key?: string; name?: string; channel?: number }

export type CloseReason = 'participant_refused' | 'permission_withdrawn' | 'notice_not_posted';

export interface RefusalGate {
  offer(frame: Frame): void;
  /** Read the sound that may go on, as the very frame that was offered. Consumers are called in the order they
   *  subscribed. Returns the unsubscribe. */
  onPass(consumer: (frame: Frame) => void): () => void;
  /** Called when sound that passed so far may no longer be kept in memory or sent: drop what `isOut` names. On a
   *  closed gate the listener is called at once. */
  onRefusal(listener: () => void): () => void;
  /** Whether sound of this person or channel has to go. Somebody without a key is out as soon as anybody is. */
  isOut(who: Who): boolean;
  /** Leave out the one person with this key, whose frames all carry it (`Frame.key`). The others go on. */
  leaveOut(key: string): void;
  /** That person is back in: their sound passes from now on. */
  letBackIn(key: string): void;
  /** The meeting was told: sound passes from now on. Does nothing once the gate is closed. */
  open(): void;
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

export function createRefusalGate({ waiting = false }: { waiting?: boolean } = {}): RefusalGate {
  const consumers = new Set<(frame: Frame) => void>();
  const listeners = new Set<() => void>();
  const out = new Set<string>();
  const isOut = ({ key }: Who): boolean => closedFor !== undefined || (out.size > 0 && (!key || out.has(key)));
  let closedFor: CloseReason | undefined;
  let told = !waiting;

  return {
    offer(frame) {
      if (told && !isOut(frame)) callAll(consumers, frame);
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
    isOut,
    leaveOut(key) {
      if (closedFor || out.has(key)) return;
      out.add(key);                   // before the listeners, as in closeAll
      callAll(listeners);
    },
    letBackIn(key) { out.delete(key); },
    open() { told = true; },
    closeAll(reason) {
      if (closedFor) return;
      closedFor = reason;             // before the listeners: a frame offered meanwhile is stopped
      callAll(listeners);
    },
    get state() { return closedFor ? 'closed' : told ? 'open' : 'waiting'; },
    get closedFor() { return closedFor; },
  };
}
