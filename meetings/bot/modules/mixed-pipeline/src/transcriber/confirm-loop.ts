/**
 * Continuous confirmation. Every pass sends the open turn's unconfirmed window again; text that stays the same
 * across passes is confirmed and published, the still-forming tail is a draft.
 *
 * Confirming moves the window forward, so a monologue confirms as it goes. When a turn closes, one last pass
 * confirms everything that is left. A turn is never lost: an empty last pass confirms the draft.
 */

import { localAgreement } from '@vexa/transcribe-buffer';
import {
  VOICE_TEXT_OVER_SILENCE, VOICE_UNDER_SEND_LEVEL, VOICE_WITHOUT_TEXT, VOICE_WITHOUT_TEXT_SEC, isMusicMarker, voicedSeconds,
  type LevelCount, type TranscriptionResult,
} from '@vexa/transcribe-whisper';
import { rms, type AudioRing, type CutClock } from './audio-ring.js';
import type { ChunkedTranscriberCallbacks, ChunkSegment } from './callbacks.js';
import { hallucinationRule } from './hallucination-gate.js';
import {
  acceptedSegments, inAudioTime, leadingTokenChars, repeatedTokens, withoutLeadingTokens, wordsWithinChars, type TimedText,
} from './output-gates.js';
import { SILENCE_RMS } from './missed-edge.js';
import { RING_MS, SAMPLE_RATE, type LaneSettings } from './settings.js';
import type { SttRetry } from './stt-retry.js';
import type { TurnNaming } from './turn-naming.js';
import type { CloseItem, OpenItem, Turn } from './turn.js';
import type { OwnedText } from './word-owner.js';

/** Shortest window a closing pass sends. */
const MIN_CLOSING_MS = 250;
/** Shortest audio worth a call at all, in seconds. */
const MIN_AUDIO_SEC = 0.2;

/** What a pass sends: `[startMs, endMs)`. Published times stop at `publishEndMs`. */
interface Window { startMs: number; publishEndMs: number; endMs: number }

/** The sound of a window, and where it lies in audio time. */
interface Sound { pcm: Float32Array; clock: CutClock }

export class ConfirmLoop {
  /** Audio is confirmed, or given up, to here over the whole session. A new turn starts no earlier, or the same
   *  sentence would be published twice. */
  confirmedToMs = 0;
  suppressed = 0;
  /** Recent confirmed text: sent with the next call as its prompt, across turns too. */
  private promptText = '';
  /** The end of what was confirmed last, to recognise a repeat of it. */
  private confirmedTail = '';
  /** End of the last closed turn. */
  private lastEndMs = 0;

  constructor(
    private readonly cb: ChunkedTranscriberCallbacks,
    private readonly settings: LaneSettings,
    private readonly ring: AudioRing,
    private readonly naming: TurnNaming,
    private readonly retry: SttRetry,
    /** Who said which part of a segment. */
    private readonly splitByOwner: (segment: TimedText, windowStart: number, turnName: string) => OwnedText[],
    private readonly now: () => number,
    private readonly log: (msg: string) => void,
    /** Where seconds cut as over silence are counted. */
    private readonly levels?: LevelCount,
  ) {}

  // ── a turn begins and ends ──────────────────────────────────────────────────

  begin(item: OpenItem, turnId: number): Turn {
    const t0 = Math.max(item.t0, this.confirmedToMs);
    this.trace(`open turn=${turnId} at=${item.t0}${t0 !== item.t0 ? ` clamped→${t0} (highwater, ${t0 - item.t0}ms skipped)` : ''}`);
    const coverFromMs = this.reclaimedStart(item, t0, turnId);
    if (this.lastEndMs > 0 && t0 - this.lastEndMs >= this.settings.silencePromptResetMs) this.promptText = '';
    return {
      clusterId: item.segId, turnId, t0, t1: t0,
      confirmedUpToMs: coverFromMs, coverFromMs,
      history: [], seq: 0, lastSubmitEndMs: 0, lastVoicedWallMs: this.now(), confirmedAny: false,
      pendingTail: [], pendingName: null, resolvedName: null,
      trackId: item.trackId, contested: item.contested, assumed: item.assumed,
    };
  }

  /** A turn source that misses speech would delete it, since only audio inside a turn is ever sent. So the gap
   *  before the turn goes with it when it carries energy. The turn's own start, which naming reads, stays. */
  private reclaimedStart(item: OpenItem, t0: number, turnId: number): number {
    const from = Math.max(this.confirmedToMs, t0 - this.settings.gapReclaimMaxMs);
    if (!this.naming.mayReclaimGap(item.trackId) || !(t0 - from >= this.settings.gapReclaimMinMs)) return t0;
    const gap = this.ring.cut(from, t0);
    const level = rms(gap);
    if (gap.length === 0 || level < this.settings.dropRms) return t0;
    this.trace(`reclaim turn=${turnId} ${from}..${t0} (${Math.round(t0 - from)}ms, rms=${level.toFixed(4)})`);
    return from;
  }

  /** The turn's end as a turn source gave it, kept inside the audio there is. */
  setEnd(turn: Turn, { t1, contextPadMs = 0 }: CloseItem): void {
    turn.t1 = Math.max(turn.confirmedUpToMs, this.ring.upToLatest(t1));
    if (contextPadMs > 0) {
      turn.contextEndMs = Math.max(turn.t1, Math.min(turn.t1 + contextPadMs, this.ring.latestAudioMs || turn.t1));
    }
    this.lastEndMs = Math.max(this.lastEndMs, turn.t1);
  }

  /** The turn is over: confirm a draft the last pass did not, clear it, and settle the name. */
  closeOut(turn: Turn): void {
    this.confirmTo(Math.max(turn.t1, turn.confirmedUpToMs));
    if (turn.pendingTail.length > 0 && turn.pendingHeard) {
      const { heard, windowStart } = turn.pendingHeard;
      // Transport tracks own confirmed text only: a draft stays with its turn.
      const promoted = this.publishByOwner(turn, this.naming.resolve(turn, true), heard, windowStart, [], !!this.cb.hintIsVerdict);
      this.confirmTo(promoted[promoted.length - 1].endMs);   // a draft may reach past the turn's end
      turn.pendingTail = [];
      this.log(`turn ${turn.turnId}: promoted ${promoted.length} draft segment(s) on close`);
    }
    if (turn.pendingName) this.cb.clearPending(turn.pendingName);
    this.naming.turnClosed(turn);
  }

  // ── one pass ────────────────────────────────────────────────────────────────

  /** Send the turn's unconfirmed window and publish what is stable; when `closing`, everything, and the turn is
   *  closed out. A closing window that was refused and will be sent again leaves the turn as it is. */
  async pass(turn: Turn, closing: boolean): Promise<void> {
    if (!(closing && turn.heldPcm)) this.skipLostAudio(turn);
    const window = this.windowOf(turn, closing);
    const sound = this.audioToSend(turn, window, closing);
    const answer = sound && await this.transcribe(turn, sound, closing);
    if (answer === 'kept for retry') return;
    const heard = answer ? this.publishable(answer.result, answer.prompt, window, sound.clock, closing) : [];
    if (heard.length > 0) {
      turn.lastVoicedWallMs = this.now();
      this.dropRepeat(heard, window.startMs);
    }
    if (closing && answer) this.noteVoiceWithoutText(turn, sound, answer.result, window, heard.length > 0);
    if (heard.length > 0) this.confirm(turn, heard, window, closing);
    if (closing) this.closeOut(turn);
  }

  /** A closing window was answered. A stretch of it that holds a voice of a second or more and got no text is
   *  recorded as missing: when nothing of it is published, all that no draft stands for, else each part the speech
   *  client cut as over silence. It asks for nothing again and changes no text. */
  private noteVoiceWithoutText(turn: Turn, { pcm, clock }: Sound, result: TranscriptionResult, window: Window, published: boolean): void {
    const spans = (result?.overSilence ?? [])
      .map(({ start, end }) => [Math.max(0, Math.floor(start * SAMPLE_RATE)), Math.min(pcm.length, Math.ceil(end * SAMPLE_RATE))])
      .filter(([a, b]) => b > a);
    if (this.levels) this.levels.overSilence += spans.reduce((n, [a, b]) => n + b - a, 0);
    const voiced = (a: number, b: number) => voicedSeconds(pcm.subarray(a, b), SAMPLE_RATE, SILENCE_RMS) >= VOICE_WITHOUT_TEXT_SEC;
    const endAt = (sample: number) => Math.min(window.endMs, clock.endAt((sample / SAMPLE_RATE) * 1000));
    if (!published) {
      const { fromMs, from } = this.withoutDraft(turn, window, clock);
      if (isMusicMarker(result?.text ?? '') || !voiced(from, pcm.length)) return;
      const cut = spans.some(([, b]) => b > from);
      this.retry.recordHeard(fromMs, endAt(pcm.length), cut ? VOICE_TEXT_OVER_SILENCE : VOICE_WITHOUT_TEXT);
      return;
    }
    for (const [a, b] of spans) if (voiced(a, b)) this.retry.recordHeard(clock.startAt((a / SAMPLE_RATE) * 1000), endAt(b), VOICE_TEXT_OVER_SILENCE);
  }

  /** Where the part of a window begins that no text stands for, in audio time and as a sample of its sound: the
   *  turn's draft stands for the audio it was heard in. */
  private withoutDraft(turn: Turn, window: Window, clock: CutClock): { fromMs: number; from: number } {
    const drafted = turn.pendingTail.length > 0 ? turn.pendingHeard?.windowEnd ?? window.endMs : window.startMs;
    const fromMs = Math.min(window.endMs, Math.max(window.startMs, drafted));
    return { fromMs, from: Math.max(0, Math.round((clock.placeOf(fromMs) / 1000) * SAMPLE_RATE)) };
  }

  /** While speech-to-text is behind, the start of the window can leave the ring. That audio is lost: record it
   *  and start where the ring does. */
  private skipLostAudio(turn: Turn): void {
    const from = this.ring.heldFromMs;
    if (from === undefined || from <= turn.confirmedUpToMs) return;
    const lostTo = Math.min(from, Math.max(turn.t1, this.ring.latestAudioMs));
    if (lostTo <= turn.confirmedUpToMs) return;
    this.retry.leftTheRing(turn, lostTo, `held-audio bound (${RING_MS / 1000}s) passed while transcription was behind`);
    turn.confirmedUpToMs = lostTo;
    this.confirmTo(lostTo);
  }

  /** An open turn reads to the newest audio, or to the edge the transport gave it: past that the audio may be
   *  the next speaker's. A closing turn reads to its end and a little context. */
  private windowOf(turn: Turn, closing: boolean): Window {
    const publishEndMs = closing ? turn.t1 : Math.max(turn.t1, turn.edgeMs ?? this.ring.latestAudioMs);
    const endMs = closing ? Math.max(publishEndMs, turn.contextEndMs ?? publishEndMs) : publishEndMs;
    return { startMs: turn.confirmedUpToMs, publishEndMs, endMs };
  }

  /** The window's sound, or null when it is not worth a call: too short, too quiet, or nothing new in it. */
  private audioToSend(turn: Turn, window: Window, closing: boolean): Sound | null {
    const { startMs, endMs } = window;
    const what = `turn=${turn.turnId} ${startMs}..${endMs}`;
    if (endMs - startMs < (closing ? MIN_CLOSING_MS : this.settings.minSubmitMs)) {
      this.trace(`skip-short ${what} (${endMs - startMs}ms) closing=${closing}`);
      return null;
    }
    if (!closing && endMs - turn.lastSubmitEndMs < this.settings.minNewAudioMs) return null;
    turn.lastSubmitEndMs = endMs;
    const pcm = (closing && turn.heldPcm) || this.ring.cut(startMs, endMs);
    const clock = (closing && turn.heldClock) || this.ring.clockOf(startMs, endMs);
    const level = rms(pcm);
    if (pcm.length < SAMPLE_RATE * MIN_AUDIO_SEC || level < this.settings.dropRms) {
      this.trace(`skip-quiet ${what} rms=${level.toFixed(4)} closing=${closing}`);
      // The turn's last window is not sent: a voice in it is recorded, but for the part a draft stands for.
      const { fromMs, from } = this.withoutDraft(turn, window, clock);
      if (closing && voicedSeconds(pcm.subarray(from), SAMPLE_RATE, SILENCE_RMS) >= VOICE_WITHOUT_TEXT_SEC) {
        this.retry.recordHeard(fromMs, endMs, VOICE_UNDER_SEND_LEVEL);
      }
      return null;
    }
    this.trace(`submit ${what} (${endMs - startMs}ms) closing=${closing}`);
    return { pcm, clock };
  }

  private async transcribe(turn: Turn, { pcm, clock }: Sound, closing: boolean):
  Promise<{ result: TranscriptionResult; prompt?: string } | 'kept for retry' | null> {
    const prompt = this.promptText ? this.promptText.slice(-this.settings.promptTailChars) : undefined;
    if (closing) this.retry.closingInFlight.add(turn);
    try {
      const result = await this.cb.transcribe(pcm, prompt);
      if (closing) turn.heldPcm = turn.heldClock = undefined;
      return { result, prompt };
    } catch (fault: any) {
      this.cb.onError?.(fault);
      this.log(`transcribe failed: ${fault?.message}`);
      // An open turn keeps its audio, and the next tick sends it. A closing window is the turn's last chance.
      if (!closing || this.retry.abandoned) return null;
      this.confirmTo(Math.max(turn.t1, turn.confirmedUpToMs));   // the next turn must not cover it again
      turn.heldClock = clock;
      return this.retry.keepForRetry(turn, pcm, fault) ? 'kept for retry' : null;
    } finally {
      this.retry.closingInFlight.delete(turn);
    }
  }

  /** What speech-to-text heard, in audio time, without what must not be published. */
  private publishable(result: TranscriptionResult, prompt: string | undefined, window: Window, clock: CutClock, closing: boolean): TimedText[] {
    const language = this.cb.language || result?.language || 'en';
    return acceptedSegments(result, !!this.cb.language, this.settings.minLanguageProbability)
      .map((segment) => clock.inAudioTime({ ...segment, start: segment.start || 0, words: segment.words?.map((word) => clock.inAudioTime(word)) }))
      .map((segment) => inAudioTime(segment, window.startMs, window.publishEndMs, language))
      .filter((s) => {
        if (!s.text || s.endMs <= s.startMs) return false;
        if (closing && s.startMs >= window.publishEndMs) return false;               // only in the context pad
        if (prompt && s.text.length > 6 && prompt.includes(s.text)) return false;    // the prompt, said back
        const rule = hallucinationRule(s.text);
        if (!rule) return true;
        this.cb.onSuppressed?.({ text: s.text, startMs: s.startMs, endMs: s.endMs, rule });
        this.log(`suppressed (${rule}) ${Math.round(s.startMs)}..${Math.round(s.endMs)}: ${s.text.length} characters`);
        this.suppressed++;
        return false;
      });
  }

  /** A window that starts in the middle of a phrase can come back with the phrase's confirmed part in front.
   *  Cut it from the first segment. */
  private dropRepeat(heard: TimedText[], windowStart: number): void {
    if (!this.confirmedTail || windowStart > this.confirmedToMs + this.settings.repeatReachMs) return;
    const first = heard[0];
    const repeated = repeatedTokens(first.text, this.confirmedTail);
    if (repeated === 0) return;
    this.log(`dropped ${repeated} leading token(s) duplicating the confirmed tail`);
    const chars = leadingTokenChars(first.text, repeated);
    first.text = withoutLeadingTokens(first.text, repeated);
    if (!first.text) heard.shift();
    else if (first.words) first.words = first.words.slice(wordsWithinChars(first.words, chars));
  }

  /** Publish what is stable as confirmed and the rest as the draft. */
  private confirm(turn: Turn, heard: TimedText[], window: Window, closing: boolean): void {
    const { confirmCount, history } = localAgreement(heard, turn.history, window.endMs, closing);
    turn.history = history;
    const name = this.naming.resolve(turn, closing);
    if (turn.pendingName && turn.pendingName !== name) this.cb.clearPending(turn.pendingName);
    const draft: ChunkSegment[] = heard.slice(confirmCount).map(({ text, startMs, endMs, language }, i) =>
      ({ text, startMs, endMs, language, segmentId: `turn:${turn.turnId}:p${i}` }));

    if (confirmCount > 0) {
      this.publishConfirmed(turn, name, heard.slice(0, confirmCount), window.startMs, closing ? [] : draft);
      turn.pendingName = draft.length > 0 ? name : null;
    } else if (draft.length > 0) {
      turn.pendingName = name;
      this.cb.publishPending(name, draft);
    } else if (turn.pendingName) {
      this.cb.clearPending(turn.pendingName);
      turn.pendingName = null;
    }
    turn.pendingTail = draft;
    turn.pendingHeard = { heard: heard.slice(confirmCount), windowStart: window.startMs, windowEnd: window.endMs };
  }

  private publishConfirmed(turn: Turn, name: string, heard: TimedText[], windowStart: number, draft: ChunkSegment[]): void {
    const confirmed = this.publishByOwner(turn, name, heard, windowStart, draft);

    // The next window starts after the last confirmed word. A segment often ends before the audio of its last
    // word does, and that audio would be transcribed, and published, again.
    const { relEnd, words } = heard[heard.length - 1];
    turn.confirmedUpToMs = windowStart + Math.max(relEnd, words?.at(-1)?.end ?? 0) * 1000;
    this.confirmTo(turn.confirmedUpToMs);
    const text = confirmed.map((s) => s.text).join(' ');
    this.confirmedTail = text.slice(-this.settings.tailDedupChars);
    this.promptText = `${this.promptText} ${text}`.slice(-this.settings.promptTailChars * 2);
  }

  /** `heard` goes out as confirmed, each part under the name of who said it. Returns what went out. */
  private publishByOwner(turn: Turn, name: string, heard: TimedText[], windowStart: number, draft: ChunkSegment[], split = true): ChunkSegment[] {
    // One segment may hold two people's words. Each run of one name goes out as one bundle, the draft with the
    // last: a draft replaces the one before it, so an earlier bundle's would be taken back by the next.
    const runs: { name: string; segments: ChunkSegment[] }[] = [];
    for (const { name: owner, text, startMs, endMs, language } of heard.flatMap((s) => (split ? this.splitByOwner(s, windowStart, name) : [{ ...s, name }]))) {
      if (runs.at(-1)?.name !== owner) runs.push({ name: owner, segments: [] });
      runs.at(-1)!.segments.push({ text, startMs, endMs, language, segmentId: this.nextId(turn) });
    }
    const last = runs[runs.length - 1];
    for (const run of runs) this.cb.publish(run.name, run.segments, run === last ? draft : []);
    const confirmed = runs.flatMap((run) => run.segments);
    this.naming.published.noteSpeaker(last.name, confirmed[confirmed.length - 1].endMs);
    // A later name for this turn repaints only what went out under the turn's own name.
    this.naming.published.remember(turn.clusterId, name, runs.filter((run) => run.name === name).flatMap((run) => run.segments));
    turn.confirmedAny = true;
    return confirmed;
  }

  private confirmTo(ms: number): void { this.confirmedToMs = Math.max(this.confirmedToMs, ms); }

  private nextId(turn: Turn): string { return `turn:${turn.turnId}:${turn.seq++}`; }

  private trace(msg: string): void { if (this.settings.traceSpans) this.cb.log?.(`[spans] ${msg}`); }
}
