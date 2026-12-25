/**
 * Samples become one start and one end per turn: hysteresis, debounce, heartbeat.
 *
 * The page is sampled on every animation frame while a tile is changing. A turn is reported once
 * when it starts and once when it ends, through onSpeaking, and only for a tile whose name
 * resolved. A turn on an unnamed tile is reported as a diagnostic and no hint is sent.
 */
import type { Detection, TeamsSpeakingIndicator } from './indicators.js';
import { isSelfDisplayName } from './name-guard.js';
import type { Participants, Participant } from './participants.js';
import { readMissingName } from './participants.js';

export type SpeakingState = 'speaking' | 'silent' | 'unknown';

/** A participant's state may not flip again sooner than this after its last change (ms). */
export const MIN_STATE_CHANGE_MS = 200;

export interface TurnsOptions {
  /** The local participant's display name; its turns are never reported on their edges. */
  selfName?: string;
  participants: Pick<Participants, 'byId'>;
  onSpeaking: (name: string, id: string, isEnd: boolean, tMs: number) => void;
  /** A turn started or ended on a tile that has no name: reported, never hinted. */
  onUnresolved: (edge: 'start' | 'end') => void;
  /** A tile entered the speaking state, and which indicator said so. */
  onTransition: (indicator: TeamsSpeakingIndicator, detail?: string) => void;
  log: (msg: string) => void;
  debounceMs: number;
  now: () => number;
}

export interface Turns {
  /** Take one sample of one participant; emit a start or an end if its state changed and held. */
  sample(participant: Participant, detection: Detection): void;
  /** Say again who is speaking now, so a listener that joined mid-turn learns it. */
  reassert(): void;
  /** Ids currently in the speaking state. */
  speakingIds(): string[];
  /** Close what is open for a participant whose tile left the page. */
  forget(participant: Participant): void;
  /** Cancel pending emissions and drop all state. */
  clear(): void;
}

interface HeldState {
  state: SpeakingState;
  lastChangeTime: number;
  /** The last state sampled with a signal was "speaking"; it outlives a lost signal. */
  speaking: boolean;
}

export function createTurns(opts: TurnsOptions): Turns {
  const { log, now } = opts;
  const states = new Map<string, HeldState>();
  const pending = new Map<string, ReturnType<typeof setTimeout>>();
  /** Turns reported as unresolved and not closed yet. A tile silent from the start opens none. */
  const unresolvedTurns = new Set<string>();
  /** Turns whose named start was emitted; only these may emit a named end. */
  const namedTurns = new Set<string>();
  let closed = false;

  function cancelPending(id: string): void {
    clearTimeout(pending.get(id));
    pending.delete(id);
  }

  function emitStart(participant: Participant): void {
    const { id, name } = participant;
    unresolvedTurns.delete(id);
    opts.onSpeaking(name, id, false, now());
    namedTurns.add(id);
  }

  function startTurn(participant: Participant): void {
    const { id } = participant;
    readMissingName(participant);
    if (!participant.name) {
      namedTurns.delete(id);
      unresolvedTurns.add(id);
      opts.onUnresolved('start');
      return;
    }
    unresolvedTurns.delete(id);
    if (isSelfDisplayName(participant.name, opts.selfName)) return;
    log(`🎤 [TeamsSpeakers] SPEAKER_START: ${id}`);
    emitStart(participant);
  }

  function endTurn(participant: Participant): void {
    const { id } = participant;
    // A name that rendered after an unresolved start does not make this a named turn.
    if (unresolvedTurns.delete(id)) {
      opts.onUnresolved('end');
      return;
    }
    readMissingName(participant);
    if (!participant.name || isSelfDisplayName(participant.name, opts.selfName)) return;
    if (!namedTurns.delete(id)) return;
    log(`🔇 [TeamsSpeakers] SPEAKER_END: ${id}`);
    opts.onSpeaking(participant.name, id, true, now());
  }

  return {
    sample(participant, detection) {
      if (closed) return;
      const { id } = participant;
      const at = now();
      const held = states.get(id);
      const next = nextState(held, detection, at);
      if (!next) return;
      if (next === 'unknown') {
        states.set(id, { state: next, lastChangeTime: at, speaking: held?.speaking ?? false });
        return;
      }
      const speaking = next === 'speaking';
      states.set(id, { state: next, lastChangeTime: at, speaking });
      // Reported before the debounce and the name rules, any of which may withhold the hint: this
      // says the detector fired, the hint says it also became a name.
      if (speaking && detection.indicator) opts.onTransition(detection.indicator, detection.detail);
      cancelPending(id);
      pending.set(id, setTimeout(() => {
        pending.delete(id);
        if (speaking) startTurn(participant);
        else endTurn(participant);
      }, opts.debounceMs));
    },
    reassert() {
      for (const id of this.speakingIds()) {
        const participant = opts.participants.byId(id);
        if (!participant) continue;
        readMissingName(participant);
        if (participant.name && !isSelfDisplayName(participant.name, opts.selfName)) emitStart(participant);
      }
    },
    speakingIds: () => [...states].filter(([, held]) => held.speaking).map(([id]) => id),
    forget(participant) {
      cancelPending(participant.id);
      if (!closed && states.get(participant.id)?.state === 'speaking') endTurn(participant);
      states.delete(participant.id);
    },
    clear() {
      closed = true;
      for (const timer of pending.values()) clearTimeout(timer);
      pending.clear();
      states.clear();
      unresolvedTurns.clear();
      namedTurns.clear();
    },
  };
}

/**
 * The one transition rule, as a function: given the state held and a sample, the next state, or
 * null when nothing changes (same state, or inside MIN_STATE_CHANGE_MS). A held state whose signal
 * is gone becomes `unknown` at once.
 */
export function nextState(
  held: { state: SpeakingState; lastChangeTime: number } | undefined,
  detection: Detection,
  nowMs: number,
): SpeakingState | null {
  if (!detection.hasSignal) return held && held.state !== 'unknown' ? 'unknown' : null;
  const sampled: SpeakingState = detection.isSpeaking ? 'speaking' : 'silent';
  if (held?.state === sampled) return null;
  if (held && nowMs - held.lastChangeTime < MIN_STATE_CHANGE_MS) return null;
  return sampled;
}
