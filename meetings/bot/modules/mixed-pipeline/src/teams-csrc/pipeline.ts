/**
 * The Teams path: mixed audio and source on/off events go in, named transcript rows come out.
 *
 * This file is wiring and lifecycle. Each rule lives in its own file: routing (`channelizer`),
 * what a lane owned (`ownership`), outages (`stt-outage`), rows (`transcript-rows`), whose a word
 * is (`doubled-words`), duplicate phrases (`contest-ledger`), names (`../naming`).
 */
import {
  GmeetCompatibleBuffer,
  type GmeetCompatibleBufferConfig,
  type GmeetCompatibleSubmissionTrigger,
} from '@vexa/transcribe-buffer';
import {
  LevelCount, VOICE_TEXT_OVER_SILENCE, VOICE_WITHOUT_TEXT, VOICE_WITHOUT_TEXT_SEC, isMusicMarker, voicedSeconds,
  type HeardLevels, type TranscriptionResult,
} from '@vexa/transcribe-whisper';
import { TrackNamer } from '../naming/index.js';
import type { TransportEvent } from '../turns/index.js';
import { PROVISIONAL_SPEAKER, SILENCE_RMS, teamsWindowHallucinationRule } from '../transcriber/index.js';
import type { MissingRange } from '../transcriber/index.js';
import { TeamsCsrcChannelizer, type TeamsCsrcChannelizerHealth, type TeamsCsrcVirtualFrame } from './channelizer.js';
import { OwnershipLog, type CsrcOwnershipInterval, type OwnershipMisfit } from './ownership.js';
import { HeldAudioBound, SttOutagePolicy } from './stt-outage.js';
import { TranscriptRows, type TeamsCsrcTranscriptSegment } from './transcript-rows.js';
import { ContestLedger } from './contest-ledger.js';
import { timedWords } from './doubled-words.js';
import { Loudness } from './loudness.js';

const SAMPLE_RATE = 16_000;
const msOf = (pcm: Float32Array): number => pcm.length / SAMPLE_RATE * 1000;
/** The most stretches of voice without text one call keeps. */
const MAX_HEARD_RANGES = 1000;

/** A turn's last answer: what it was given and what came back, until the turn closes. Never published. */
interface LastAnswer {
  audio: Float32Array;
  startMs: number;
  endMs: number;
  text: string;
  overSilence: { start: number; end: number }[];
  /** Text of this turn was published after this answer came. */
  publishedAfter: boolean;
}

/** What the transcription call is told about the window it is given. */
export interface TeamsTranscribeContext {
  csrc: number;
  sourceKey: string;
  forced: boolean;
  trigger: 'scheduled' | 'forced' | 'buffer';
  bufferTrigger: GmeetCompatibleSubmissionTrigger;
}

export interface TeamsCsrcGmeetPipelineOptions {
  transcribe: (pcm: Float32Array, prompt?: string, context?: TeamsTranscribeContext) => Promise<TranscriptionResult>;
  onSegment: (segment: TeamsCsrcTranscriptSegment) => void;
  /** A completed row was refused because its time does not fit what its source owned. Once per row. */
  onRejectedOwnership?: (segment: TeamsCsrcTranscriptSegment, intervals: CsrcOwnershipInterval[], misfit: OwnershipMisfit) => void;
  /** Every frame the channelizer actually routes. For evaluation and telemetry. */
  onRoutedFrame?: (frame: TeamsCsrcVirtualFrame) => void;
  onError?: (error: unknown) => void;
  /** Our own Teams display name; never a participant's. */
  selfName?: string;
  /** A source's "on" event may arrive after its first audio. Default: 600 ms. */
  lookbackMs?: number;
  /** A transcribed segment may begin before Teams reports the source active. Default: 1200 ms. */
  ownershipLookbackMs?: number;
  /** An off/on flicker shorter than this keeps the same turn. Default: 1000 ms. */
  onsetGapMs?: number;
  /** A new source nested in an established one is held this long before it gets audio. Default: 1500 ms. */
  flickerHoldMs?: number;
  /** How far a segment may run past the end of what its source owned. Default: 600 ms. */
  ownershipSlackMs?: number;
  /** How long a source has been quiet when its "off" arrives. Default: 800 ms, the sensor's own. */
  sourceQuietMs?: number;
  /** A draft not yet confirmed after this long is published as durable. Default: 4000 ms. */
  persistTimeoutMs?: number;
  /** Transcription window tuning. Defaults are identical to Google Meet. */
  buffer?: GmeetCompatibleBufferConfig;
  /** A failed request is sent again after this delay, doubling up to `sttRetryMaxMs`, for as long
   *  as the lane runs. Defaults 5000 / 60000. */
  sttRetryBaseMs?: number;
  sttRetryMaxMs?: number;
  /** After dispose begins, failed requests are retried back to back until this deadline (ms);
   *  then the window is given up and reported. Default 120000. */
  finalPassMs?: number;
  /** The most audio the requests waiting for a retry hold together (ms); past it the oldest are given up and
   *  reported. Default 600000. */
  heldAudioMaxMs?: number;
}

export interface TeamsCsrcGmeetPipelineHealth extends TeamsCsrcChannelizerHealth {
  turns: number;
  /** Turn keys the transcription window still holds. Bounded by the lanes active at once, never
   *  by the meeting's turn count. */
  openSources: number;
  inFlight: number;
  rejectedOwnership: number;
  timeoutPromotions: number;
  contestedPairs: number;
}

export class TeamsCsrcGmeetPipeline {
  private readonly channelizer: TeamsCsrcChannelizer;
  private readonly window: GmeetCompatibleBuffer;
  private readonly namer: TrackNamer;
  private readonly ownership: OwnershipLog;
  private readonly outage: SttOutagePolicy;
  private readonly rows: TranscriptRows;
  private readonly contests: ContestLedger;
  private readonly loudness = new Loudness(SAMPLE_RATE);
  private readonly sourceQuietMs: number;
  private readonly onsetGapMs: number;
  /** Each source's current turn. */
  private readonly lanes = new Map<number, { sourceKey: string; turn: number; lastAudioMs: number }>();
  private turnCount = 0;
  /** Transcription requests not yet answered, and turns not yet flushed. */
  private readonly inFlight = new Set<Promise<void>>();
  /** The requests not yet answered, by turn. */
  private readonly inFlightOf = new Map<string, Set<Promise<void>>>();
  private readonly closing = new Set<Promise<void>>();
  /** The turn of each request not yet answered. */
  private readonly unanswered: string[] = [];
  /** How loud the routed frames were: numbers only. */
  private readonly levels: LevelCount;
  /** Each open turn's last answer. */
  private readonly lastAnswer = new Map<string, LastAnswer>();
  /** Stretches a voice was heard in that got no text. */
  private readonly heard: MissingRange[] = [];

  constructor(private readonly options: TeamsCsrcGmeetPipelineOptions) {
    this.onsetGapMs = Math.max(0, options.onsetGapMs ?? 1000);
    this.levels = new LevelCount(SAMPLE_RATE, options.buffer?.silenceRmsThreshold ?? SILENCE_RMS);
    this.sourceQuietMs = Math.max(0, options.sourceQuietMs ?? 800);
    this.ownership = new OwnershipLog();
    this.outage = new SttOutagePolicy(options);
    this.contests = new ContestLedger();
    this.namer = new TrackNamer({
      selfName: options.selfName,
      // Teams sometimes shows a media handle instead of a person's display name.
      requireCanonicalDisplayName: true,
      onNamed: (trackId) => this.rows.repaintSource(Number(trackId), this.namer.labelFor(trackId)),
    });
    this.window = new GmeetCompatibleBuffer({
      ...options.buffer,
      // A trailing draft stays visible after a confirmed prefix; otherwise it can hide for seconds.
      publishTrailingDraftAfterPrefix: true,
      // A new turn key already marks a break in a lane; a second trigger on input gaps would bypass
      // the one submission timer.
      flushOnInputGap: false,
      isHallucination: options.buffer?.isHallucination ?? ((text) => teamsWindowHallucinationRule(text) !== null),
    });
    this.rows = new TranscriptRows({
      labelFor: (csrc) => this.namer.labelFor(String(csrc)),
      ownership: this.ownership,
      contests: this.contests,
      sounding: (csrc) => this.ownership.soundingFor(csrc, this.sourceQuietMs),
      mix: this.loudness,
      onSegment: options.onSegment,
      onRejectedOwnership: options.onRejectedOwnership,
      ownershipLookbackMs: Math.max(0, options.ownershipLookbackMs ?? 1200),
      ownershipSlackMs: Math.max(0, options.ownershipSlackMs ?? 600),
      persistTimeoutMs: Math.max(0, options.persistTimeoutMs ?? 4000),
    });
    this.channelizer = new TeamsCsrcChannelizer({
      lookbackMs: options.lookbackMs,
      flickerHoldMs: options.flickerHoldMs,
      onFrame: (frame) => {
        options.onRoutedFrame?.(frame);
        this.contests.recordRoutedSpan(frame.csrc, frame.tsMs, frame.tsMs + msOf(frame.pcm));
        this.routeFrame(frame.csrc, frame.pcm, frame.tsMs);
      },
    });
    this.window.onSegmentReady = (sourceKey, _name, audio, trigger) => this.submit(sourceKey, audio, trigger);
    this.window.onSegmentPending = (sourceKey, _name, text, startMs, language) =>
      this.rows.draft(sourceKey, text, startMs, language);
    this.window.onSegmentConfirmed = (sourceKey, _name, text, startMs, endMs, segmentId, language) => {
      const last = this.lastAnswer.get(sourceKey);
      if (last && text.trim()) last.publishedAfter = true;
      this.rows.confirm(sourceKey, segmentId, text, startMs, endMs, language);
    };
  }

  // ── what goes in ──────────────────────────────────────────────────────────────────────────────

  /** One frame of the mixed stream. Routes it, moves the namer's clock, promotes overdue drafts. */
  feedMixedAudio(pcm: Float32Array, tsMs: number): void {
    this.loudness.note(pcm, tsMs);
    this.channelizer.feedAudio(pcm, tsMs);
    this.namer.tick(tsMs + msOf(pcm));
    this.rows.promoteTimedOutDrafts(tsMs);
  }

  /** A source became audible or went quiet. Feeds the namer, the ownership log and the channelizer. */
  recordTransportEvent(event: TransportEvent): void {
    const soundMs = event.active ? event.tMs : event.tMs - this.sourceQuietMs;
    this.namer.setTrackActive(String(event.csrc), event.active, soundMs);
    this.ownership.record(event);
    this.rows.ownershipChanged(event.csrc);
    this.channelizer.recordTransportEvent(event);
    this.rows.sourceChanged(soundMs);
  }

  /** Teams' active-speaker hint. It names a lane; it never cuts audio. */
  recordHint(name: string, tMs: number, isEnd = false): void { this.namer.recordHint(name, tMs, isEnd); }

  /** The author of a Teams caption: independent name evidence. */
  recordCaption(name: string, tMs: number): void { this.namer.recordCaption(name, tMs); }

  /** A participant-list name: canonical casing, and what elimination reasons over. */
  recordRosterName(name: string, tMs?: number): void { this.namer.recordRosterName(name, tMs); }

  /** How complete the observed participant list was. */
  recordRosterCoverage(named: number, participants: number, tMs?: number): void {
    this.namer.recordRosterCoverage(named, participants, tMs);
  }

  // ── lifecycle and state ───────────────────────────────────────────────────────────────────────

  /** Ask for a lane's window to be transcribed now. For deterministic replay; live runs use the
   *  window's own two-second cadence. */
  async requestTranscription(csrc: number, force = false): Promise<boolean> {
    const lane = this.lanes.get(csrc);
    if (!lane) return false;
    const requested = await this.window.requestTranscription(lane.sourceKey, force);
    await this.answered();
    return requested;
  }

  /** Publish overdue drafts, submit every lane's remaining audio at once, wait for it all to land. */
  async flush(): Promise<void> {
    this.rows.promoteTimedOutDrafts(Infinity);
    await Promise.all([...this.lanes.values()].map(({ sourceKey }) => this.flushTurn(sourceKey)));
    while (this.closing.size || this.inFlight.size) await Promise.all([...this.closing, ...this.inFlight]);
  }

  /** End of meeting: start the final pass, flush, let the namer give its last word, release the window. */
  async dispose(): Promise<void> {
    this.outage.beginFinalPass();
    await this.flush();
    this.namer.finish();
    this.window.removeAll();
    for (const sourceKey of [...this.lastAnswer.keys()]) this.noteVoiceWithoutText(sourceKey);
  }

  /** The host will wait no longer: every window still without an answer is recorded as missing with `reason`.
   *  Idempotent. Answers that still arrive are published. */
  abandon(reason: string): void {
    this.outage.abandon(reason, [...new Set(this.unanswered)].map((sourceKey) => {
      const { csrc, audioEndMs = 0 } = this.rows.turn(sourceKey) ?? {};
      return { speakerName: `CSRC ${csrc ?? sourceKey}`, startMs: this.window.getBufferStartMs(sourceKey), endMs: audioEndMs };
    }));
  }

  /** Sources that have had a lane. */
  activeCsrcs(): number[] { return [...this.lanes.keys()]; }

  /** Every window this path gave up on, and every stretch a voice was heard in that got no text, by capture
   *  time (epoch ms). */
  missingRanges(): MissingRange[] {
    return [...this.outage.missingRanges(), ...this.heard.map((range) => ({ ...range }))].sort((a, b) => a.startMs - b.startMs);
  }

  /** How loud the routed audio was, and how much of it was cut as over silence. */
  audioLevels(): HeardLevels { return this.levels.levels(); }

  health(): TeamsCsrcGmeetPipelineHealth {
    return {
      ...this.channelizer.health(),
      turns: this.turnCount,
      openSources: this.window.getActiveSpeakers().length,
      inFlight: this.inFlight.size,
      rejectedOwnership: this.rows.rejectedOwnership(),
      timeoutPromotions: this.rows.timeoutPromotions(),
      contestedPairs: this.contests.contestedPairs(),
    };
  }

  // ── a frame's way through, in order ───────────────────────────────────────────────────────────

  /** Feed a routed frame to its lane's current turn. A gap longer than `onsetGapMs` closes the
   *  turn and opens the next under a new key, `csrc-<id>:<turn>`. */
  private routeFrame(csrc: number, pcm: Float32Array, tsMs: number): void {
    let lane = this.lanes.get(csrc);
    if (!lane || tsMs - lane.lastAudioMs > this.onsetGapMs) {
      if (lane) this.closeTurn(lane.sourceKey);
      const turn = (lane?.turn ?? 0) + 1;
      lane = { sourceKey: `csrc-${csrc}:${turn}`, turn, lastAudioMs: tsMs };
      this.lanes.set(csrc, lane);
      this.turnCount++;
      this.rows.openTurn(lane.sourceKey, csrc, tsMs);
      this.window.addSpeaker(lane.sourceKey, `CSRC ${csrc}`);
    }
    lane.lastAudioMs = tsMs;
    this.levels.addFrame(pcm);
    this.rows.noteAudio(lane.sourceKey, tsMs + msOf(pcm));
    this.window.feedAudio(lane.sourceKey, pcm, tsMs);
  }

  /** The window has audio ready for a turn: transcribe it (through the outage policy), hand the
   *  result back to the window, and give the word times to the contest ledger. */
  private submit(sourceKey: string, audio: Float32Array, trigger?: GmeetCompatibleSubmissionTrigger): void {
    const prompt = this.window.getLastConfirmedText(sourceKey) || undefined;
    const job = this.transcribe(sourceKey, audio, prompt, trigger ?? 'input-gap');
    track(this.inFlight, job);
    const own = this.inFlightOf.get(sourceKey) ?? new Set<Promise<void>>();
    this.inFlightOf.set(sourceKey, own);
    track(own, job);
    void job.finally(() => { if (!own.size) this.inFlightOf.delete(sourceKey); });
  }

  private async transcribe(
    sourceKey: string, audio: Float32Array, prompt: string | undefined, bufferTrigger: GmeetCompatibleSubmissionTrigger,
  ): Promise<void> {
    const csrc = this.rows.turn(sourceKey)?.csrc;
    this.unanswered.push(sourceKey);
    const startMs = this.window.getBufferStartMs(sourceKey);
    try {
      if (csrc === undefined) throw new Error(`unknown CSRC source ${sourceKey}`);
      const trigger = triggerKind(bufferTrigger);
      const context = { csrc, sourceKey, forced: trigger === 'forced', trigger, bufferTrigger };
      const { text, segments, language, overSilence } = await this.outage.run(() => this.options.transcribe(audio, prompt, context), audio.length);
      const endMs = this.rows.turn(sourceKey)?.audioEndMs ?? 0;
      this.lastAnswer.set(sourceKey, {
        audio, startMs: endMs - msOf(audio), endMs, text: (text ?? '').trim(), overSilence: overSilence ?? [], publishedAfter: false,
      });
      this.contests.recordSubmission({ sourceKey, segments: segments ?? [], observedAtMs: this.rows.turn(sourceKey)?.audioEndMs });
      this.rows.noteAnswer(sourceKey, timedWords(segments ?? [], this.contests.clock(csrc, startMs)));
      this.window.handleTranscriptionResult(sourceKey, (text ?? '').trim(), segments?.at(-1)?.end, segments, language);
      this.rows.refreshContests(sourceKey);
    } catch (error) {
      const endMs = this.rows.turn(sourceKey)?.audioEndMs ?? Date.now();
      this.lastAnswer.delete(sourceKey);
      if (error instanceof HeldAudioBound && this.window.hasSpeaker(sourceKey)) {
        this.giveUpWindow(sourceKey, csrc, endMs, error);
        return;
      }
      this.outage.recordGivenUp(`CSRC ${csrc ?? sourceKey}`, endMs - msOf(audio), endMs, error);
      this.window.handleTranscriptionResult(sourceKey, '');
    } finally {
      this.unanswered.splice(this.unanswered.indexOf(sourceKey), 1);
    }
  }

  /** The held-audio bound gave a window up: everything the window holds is recorded as missing and leaves it, so it
   *  is not sent again and no later text covers the gap. An open turn goes on in an empty window. */
  private giveUpWindow(sourceKey: string, csrc: number | undefined, endMs: number, error: HeldAudioBound): void {
    const startMs = this.window.getBufferStartMs(sourceKey);
    this.outage.recordGivenUp(`CSRC ${csrc ?? sourceKey}`, Math.min(startMs, endMs), endMs, error);
    this.window.removeSpeaker(sourceKey);
    if (csrc !== undefined && this.lanes.get(csrc)?.sourceKey === sourceKey) this.window.addSpeaker(sourceKey, `CSRC ${csrc}`);
  }

  /** A turn will not be fed again: flush it, then release its key so timers and bookkeeping do
   *  not grow with the meeting's turn count. Release strictly after the flush has landed. */
  private closeTurn(sourceKey: string): void {
    track(this.closing, this.flushTurn(sourceKey)
      .catch((error) => this.options.onError?.(error))
      .finally(() => {
        this.window.removeSpeaker(sourceKey);
        this.noteVoiceWithoutText(sourceKey);
        this.rows.releaseTurn(sourceKey);
      }));
  }

  /** Flush one turn and wait for its own requests: another lane's outage does not hold it. */
  private async flushTurn(sourceKey: string): Promise<void> {
    await this.window.flushSpeaker(sourceKey, true);
    for (let own = this.inFlightOf.get(sourceKey); own?.size; own = this.inFlightOf.get(sourceKey)) await Promise.all([...own]);
  }

  /** A turn has closed. When its last answer was followed by no published text and the audio it answered holds a
   *  voice of a second or more, that audio is recorded as missing; when text was published, each part of it the
   *  speech client cut as over silence is. One mixed stream, so no speaker is claimed. It asks for nothing again
   *  and changes no text. */
  private noteVoiceWithoutText(sourceKey: string): void {
    const last = this.lastAnswer.get(sourceKey);
    this.lastAnswer.delete(sourceKey);
    if (!last) return;
    const spans = last.overSilence
      .map(({ start, end }) => [Math.max(0, Math.floor(start * SAMPLE_RATE)), Math.min(last.audio.length, Math.ceil(end * SAMPLE_RATE))])
      .filter(([a, b]) => b > a);
    this.levels.overSilence += spans.reduce((n, [a, b]) => n + b - a, 0);
    const minRms = this.options.buffer?.silenceRmsThreshold ?? SILENCE_RMS;
    const voiced = (a: number, b: number) => voicedSeconds(last.audio.subarray(a, b), SAMPLE_RATE, minRms) >= VOICE_WITHOUT_TEXT_SEC;
    const at = (sample: number) => last.startMs + (sample / SAMPLE_RATE) * 1000;
    if (!last.publishedAfter) {
      if (!isMusicMarker(last.text) && voiced(0, last.audio.length)) {
        this.recordHeard(last.startMs, last.endMs, spans.length ? VOICE_TEXT_OVER_SILENCE : VOICE_WITHOUT_TEXT);
      }
      return;
    }
    for (const [a, b] of spans) if (voiced(a, b)) this.recordHeard(at(a), at(b), VOICE_TEXT_OVER_SILENCE);
  }

  /** Stretches of one reason that touch or overlap become one range. */
  private recordHeard(startMs: number, endMs: number, reason: string): void {
    if (!(endMs > startMs)) return;
    const same = this.heard.find((r) => r.reason === reason && startMs - r.endMs <= 50 && r.startMs - endMs <= 50);
    if (same) {
      same.startMs = Math.min(same.startMs, startMs);
      same.endMs = Math.max(same.endMs, endMs);
    } else if (this.heard.length < MAX_HEARD_RANGES) {
      this.heard.push({ speakerName: PROVISIONAL_SPEAKER, startMs, endMs, reason });
    }
  }

  /** Every request sent so far has been answered or given up. */
  private async answered(): Promise<void> {
    while (this.inFlight.size) await Promise.all([...this.inFlight]);
  }
}

/** Keep a job in the set until it is done. */
function track(jobs: Set<Promise<void>>, job: Promise<void>): void {
  jobs.add(job);
  void job.finally(() => jobs.delete(job));
}

function triggerKind(trigger: GmeetCompatibleSubmissionTrigger): TeamsTranscribeContext['trigger'] {
  if (trigger === 'interval' || trigger === 'manual') return 'scheduled';
  return trigger === 'input-gap' ? 'buffer' : 'forced';
}
