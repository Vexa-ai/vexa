/**
 * Audible audio that arrived while no turn was open. Only the segmenter's edge opens a turn, so one missed
 * edge would leave everything after it untranscribed: once enough has added up, the lane opens a turn itself.
 *
 * Audio under the send level with no turn open is never sent. A stretch of it that holds a voice of a second or
 * more is noted by its times only, and handed out once no turn can take it in any more.
 */

import { VOICE_WITHOUT_TEXT_SEC, voicedSeconds } from '@vexa/transcribe-whisper';
import { rms } from './audio-ring.js';
import { SAMPLE_RATE, type LaneSettings } from './settings.js';

/** Frames quieter than this are silence, not quiet speech. */
export const SILENCE_RMS = 0.0025;
/** The longest quiet stretch judged at once (ms). */
const QUIET_MAX_MS = 30_000;
/** Quiet frames further apart than this belong to two stretches (ms). */
const QUIET_JOIN_MS = 200;

/** A stretch never sent: where it lies in capture time. */
export interface QuietVoice { fromMs: number; toMs: number }

export class MissedEdge {
  private fromMs: number | null = null;
  private toMs = 0;
  private audibleMs = 0;
  /** Doubled each time a turn opened this way turned out to hold no speech, up to four times missedOpenMs. */
  private neededMs: number;

  /** The quiet stretch being heard now, and the stretches with a voice in them not handed out yet. */
  private quiet: { fromMs: number; toMs: number; chunks: Float32Array[] } | null = null;
  private quietVoices: QuietVoice[] = [];

  constructor(private readonly settings: LaneSettings) { this.neededMs = settings.missedOpenMs; }

  /** One frame heard with no turn open. A real pause starts the count over: scattered noise never adds up. */
  hear(pcm: Float32Array, tsMs: number): void {
    const level = rms(pcm);
    this.hearQuiet(pcm, tsMs, level);
    if (level < this.settings.dropRms) return;
    if (this.fromMs === null || tsMs - this.toMs >= this.settings.silencePromptResetMs) { this.fromMs = tsMs; this.audibleMs = 0; }
    this.toMs = tsMs + (pcm.length / SAMPLE_RATE) * 1000;
    this.audibleMs += this.toMs - tsMs;
  }

  /** Where the missed turn starts and how much audible audio it has so far, or null while too little. */
  due(): { fromMs: number; audibleMs: number } | null {
    return this.fromMs === null || this.audibleMs < this.neededMs ? null : { fromMs: this.fromMs, audibleMs: this.audibleMs };
  }

  /** A turn opened and sends its audio from `coverFromMs` on: a quiet stretch that reaches into it is not
   *  counted, since part of it is sent. */
  turnOpened(coverFromMs = Infinity): void {
    this.fromMs = null; this.audibleMs = 0;
    this.closeQuiet();
    this.quietVoices = this.quietVoices.filter((q) => q.toMs <= coverFromMs);
  }

  /** The quiet stretches with a voice that no turn can take in any more: those ending at least `reachMs`
   *  before `nowMs`, or all of them when `nowMs` is undefined (the lane has ended). */
  takeQuietVoices(nowMs?: number, reachMs = 0): QuietVoice[] {
    if (nowMs === undefined) this.closeQuiet();
    const done = this.quietVoices.filter((q) => nowMs === undefined || q.toMs + reachMs <= nowMs);
    this.quietVoices = this.quietVoices.filter((q) => !done.includes(q));
    return done;
  }

  private hearQuiet(pcm: Float32Array, tsMs: number, level: number): void {
    const toMs = tsMs + (pcm.length / SAMPLE_RATE) * 1000;
    if (level < SILENCE_RMS || level >= this.settings.dropRms) { this.closeQuiet(); return; }
    if (this.quiet && (tsMs - this.quiet.toMs > QUIET_JOIN_MS || toMs - this.quiet.fromMs > QUIET_MAX_MS)) this.closeQuiet();
    if (!this.quiet) this.quiet = { fromMs: tsMs, toMs, chunks: [] };
    this.quiet.chunks.push(pcm);
    this.quiet.toMs = toMs;
  }

  private closeQuiet(): void {
    const quiet = this.quiet;
    this.quiet = null;
    if (!quiet || quiet.toMs - quiet.fromMs < VOICE_WITHOUT_TEXT_SEC * 1000) return;
    const pcm = new Float32Array(quiet.chunks.reduce((n, c) => n + c.length, 0));
    let at = 0;
    for (const c of quiet.chunks) { pcm.set(c, at); at += c.length; }
    if (voicedSeconds(pcm, SAMPLE_RATE, SILENCE_RMS) >= VOICE_WITHOUT_TEXT_SEC) {
      this.quietVoices.push({ fromMs: quiet.fromMs, toMs: quiet.toMs });
    }
  }

  /** The segmenter opened a turn, so it works. */
  sourceSpoke(): void { this.neededMs = this.settings.missedOpenMs; }

  /** The turn opened here was noise: wait for twice as much next time, up to four times the setting. */
  wasNoise(): void { this.neededMs = Math.min(this.neededMs * 2, 4 * this.settings.missedOpenMs); }
}
