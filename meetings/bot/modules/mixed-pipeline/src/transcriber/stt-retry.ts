/**
 * Audio that speech-to-text refused, and audio that is lost. A turn's closing window is its last chance: when it
 * is refused, its audio is kept and sent again later. What is finally lost is recorded as a missing range.
 */

import { speakerInLog } from '@vexa/transcribe-buffer';
import type { ChunkedTranscriberCallbacks, MissingRange } from './callbacks.js';
import { PROVISIONAL_SPEAKER, SAMPLE_RATE } from './settings.js';
import { speakerOf, type Turn } from './turn.js';

/** Defaults of the host's `sttRetry*` options. */
const RETRY = { baseMs: 30_000, max: 3, holdSec: 120 } as const;

const seconds = (ms: number): string => (ms / 1000).toFixed(1);
/** The most stretches of voice without text one call keeps. */
const MAX_HEARD_RANGES = 1000;

export class SttRetry {
  /** Turns whose closing window is at speech-to-text right now. */
  readonly closingInFlight = new Set<Turn>();
  /** The lane is shutting down: nothing is held for later any more. */
  stopping = false;
  /** The host waits no longer: everything still owed is already recorded. */
  abandoned = false;
  private deferred: { turn: Turn; dueAt: number }[] = [];
  private missing: MissingRange[] = [];
  /** Stretches of voice without text among `missing`. */
  private heardCount = 0;

  constructor(
    private readonly cb: ChunkedTranscriberCallbacks,
    private readonly now: () => number,
    private readonly log: (msg: string) => void,
  ) {}

  /** A closing window was refused. True when it is kept for another try: the turn must then stay open. */
  keepForRetry(turn: Turn, pcm: Float32Array, fault: { kind?: string; status?: number } | undefined): boolean {
    const failures = turn.closeFailures = (turn.closeFailures ?? 0) + 1;
    const what = `${fault?.kind ?? 'error'}${fault?.status ? ` HTTP ${fault.status}` : ''}`;
    const holdSec = this.cb.sttRetryHoldSec ?? RETRY.holdSec;
    const heldSec = this.deferred.reduce((n, d) => n + (d.turn.heldPcm?.length ?? 0), 0) / SAMPLE_RATE;
    const audioSec = pcm.length / SAMPLE_RATE;
    if (failures > Math.max(0, this.cb.sttRetryMax ?? RETRY.max)) {
      return this.giveUp(turn, `stt refused the window after ${failures} attempt(s) (${what})`);
    }
    if (this.stopping) return this.giveUp(turn, `stt refused the window at stop (${what})`);
    if (heldSec + audioSec > holdSec) {
      return this.giveUp(turn, `stt refused the window and the retry hold bound (${holdSec}s) is full (${what})`);
    }
    const delay = (this.cb.sttRetryBaseMs ?? RETRY.baseMs) * 2 ** (failures - 1);
    turn.heldPcm = pcm;
    this.deferred.push({ turn, dueAt: this.now() + delay });
    this.log(`[STT-RETRY] turn ${turn.turnId} closing window (${audioSec.toFixed(1)}s) refused `
      + `(${what}, attempt ${failures}) — kept, sending again in ${seconds(delay)}s`);
    return true;
  }

  hasDue(): boolean { return this.deferred.some((d) => d.dueAt <= this.now()); }

  /** The turns whose retry is due; they are no longer held here. */
  takeDue(): Turn[] {
    const now = this.now();
    const due = this.deferred.filter((d) => d.dueAt <= now);
    this.deferred = this.deferred.filter((d) => d.dueAt > now);
    return due.map((d) => d.turn);
  }

  /** The meeting is over: take the turn held longest, due or not. */
  takeNext(): Turn | undefined { return this.deferred.shift()?.turn; }

  /** The host waits no longer: record every window still owed, and the audio after `confirmedTo` that the queue
   *  never reached (`unqueuedTo`). An answer that still comes is published; a later failure is not recorded again. */
  abandon(reason: string, open: Turn | null, confirmedTo: number, unqueuedTo: number | null): void {
    const owed = new Set([...this.deferred.map((d) => d.turn), ...this.closingInFlight, ...(open ? [open] : [])]);
    this.deferred = [];
    for (const turn of owed) this.recordClosingWindow(turn, reason);
    const knownTo = Math.max(confirmedTo, ...[...owed].map((turn) => turn.t1));
    if (unqueuedTo !== null && unqueuedTo > knownTo) {
      this.missing.push({ speakerName: PROVISIONAL_SPEAKER, startMs: knownTo, endMs: unqueuedTo, reason });
    }
    this.abandoned = true;
    this.log(`[AUDIO-DROPPED] abandoned at stop — ${this.missing.length} missing range(s) recorded (${reason})`);
  }

  /** The start of an open turn's window has left the ring. Losses that follow each other become one range. */
  leftTheRing(turn: Turn, endMs: number, reason: string): void {
    const speakerName = speakerOf(turn);
    const startMs = turn.confirmedUpToMs;
    const last = this.missing.at(-1);
    if (last && last.reason === reason && last.speakerName === speakerName && startMs - last.endMs <= 50) {
      last.endMs = Math.max(last.endMs, endMs);
    } else {
      this.missing.push({ speakerName, startMs, endMs, reason });
    }
    this.log(`[AUDIO-DROPPED] turn ${turn.turnId}: ${seconds(endMs - startMs)}s no longer held (${startMs}..${endMs}) — ${reason}`);
  }

  /** A voice was heard in `[startMs, endMs)` and no text came of it (`reason`). One mixed stream, so no speaker is
   *  claimed. Stretches of one reason that touch or overlap become one range. It asks for nothing again. */
  recordHeard(startMs: number, endMs: number, reason: string): void {
    if (!(endMs > startMs)) return;
    const same = this.missing.find((r) => r.reason === reason && r.speakerName === PROVISIONAL_SPEAKER
      && startMs - r.endMs <= 50 && r.startMs - endMs <= 50);
    if (same) {
      same.startMs = Math.min(same.startMs, startMs);
      same.endMs = Math.max(same.endMs, endMs);
    } else if (this.heardCount < MAX_HEARD_RANGES) {
      this.heardCount++;
      this.missing.push({ speakerName: PROVISIONAL_SPEAKER, startMs, endMs, reason });
    }
    this.log(`[VOICE-NO-TEXT] ${seconds(endMs - startMs)}s (${Math.round(startMs)}..${Math.round(endMs)}) — ${reason}`);
  }

  /** A turn sends its audio from `fromMs` on: a stretch recorded as too quiet to send that reaches into it is
   *  taken back, since part of it is sent now. */
  takeBackUnsent(fromMs: number, reason: string): void {
    const kept = this.missing.filter((r) => !(r.reason === reason && r.endMs > fromMs));
    this.heardCount -= this.missing.length - kept.length;
    this.missing = kept;
  }

  missingRanges(): MissingRange[] { return this.missing.map((range) => ({ ...range })); }

  private giveUp(turn: Turn, reason: string): false {
    this.recordClosingWindow(turn, reason);
    turn.heldPcm = turn.heldClock = undefined;
    return false;
  }

  /** Record the turn's closing window as missing. Its draft is published when it closes, so the loss starts
   *  where the draft ends. */
  private recordClosingWindow(turn: Turn, reason: string): void {
    if (this.abandoned) return;
    const endMs = Math.max(turn.t1, turn.confirmedUpToMs);
    const startMs = Math.min(endMs, Math.max(turn.confirmedUpToMs, turn.pendingTail.at(-1)?.endMs ?? turn.confirmedUpToMs));
    if (!(endMs > startMs)) return;
    const speakerName = speakerOf(turn);
    this.missing.push({ speakerName, startMs, endMs, reason });
    this.log(`[AUDIO-DROPPED] turn ${turn.turnId} ${speakerInLog(speakerName)}: ${seconds(endMs - startMs)}s lost (${startMs}..${endMs}) — ${reason}`);
  }
}
