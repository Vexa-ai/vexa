/**
 * The recording of a whole page: wait for the page's audio, mix it, record the mix, and keep recording
 * whatever breaks.
 *
 * Three things can fail while a meeting goes on: the audio context that mixes, the recorder, and the page's
 * own playback. When one does, the tap makes the page play again, starts a new mix and a new recorder, and
 * goes on in a new part (`RecordingChunk.part`), trying until stop(). A final chunk sent while nothing was
 * being recorded says so (`stopped`).
 */
import { DEFAULT_TIMESLICE_MS, MediaRecorderChunker } from "./chunker.js";
import { DynamicAudioMixer } from "./mixer.js";
import { pageLog } from "./page-log.js";
import { playbackFailed, revivePlayback } from "./playback.js";
import type { Outage, RecordingPart, RecordingTap, RecordingTapOptions } from "./types.js";

/** start() waits this many scans for the first audio, then returns and lets the recording start later. */
const FIRST_AUDIO_SCANS = 5;
/** Longest wait between two attempts to restart. */
const MAX_RESTART_WAIT_MS = 15_000;
/** One device failure reaches the contexts and the elements within this time, in any order. */
const FAILURE_SPREAD_MS = 200;

const messageOf = (err: any): string => String(err?.message || err);

export class PageRecording implements RecordingTap {
  private readonly timesliceMs: number;
  private readonly intervalMs: number;
  private mixer: DynamicAudioMixer | null = null;
  private chunker: MediaRecorderChunker | null = null;
  private stopped = false;
  /** The first recorder's start; null until there was audio to record. */
  private starting: Promise<void> | null = null;

  private watch: ReturnType<typeof setInterval> | null = null;
  private restarting: Promise<void> | null = null;
  /** Cuts a restart's wait short. */
  private wake: (() => void) | null = null;
  /** Restarts tried since a chunk last arrived. */
  private attempts = 0;
  /** The next chunk's number while there is no recorder to ask. */
  private nextSeq = 0;
  /** Set while nothing is being recorded. */
  private outage: Outage | null = null;

  constructor(private readonly opts: RecordingTapOptions & { scanIntervalMs?: number }) {
    this.timesliceMs = opts.timesliceMs ?? DEFAULT_TIMESLICE_MS;
    this.intervalMs = opts.scanIntervalMs ?? 2000;
  }

  /**
   * Start recording at the page's first audio, so that second 0 has sound. Participants' audio appears a
   * moment after the bot is let in, or much later when nobody speaks: after a bounded wait this returns,
   * and the recording starts with the first stream, however late.
   */
  async start(): Promise<void> {
    this.stopped = false;
    this.mixer = this.newMixer(false);
    // Always through this.mixer: a mixer whose context fails during the wait is replaced.
    for (let i = 0; i < FIRST_AUDIO_SCANS; i++) {
      this.mixer.scan();
      if (this.mixer.connectedCount > 0) break;
      await new Promise((r) => setTimeout(r, this.intervalMs));
      if (this.stopped) return;
    }
    if (this.mixer.connectedCount > 0) {
      this.mixer.start();
      await this.startRecorder(this.mixer);
      return;
    }
    pageLog("no audio streams yet — recording starts with the first one");
    this.mixer.onAdded = () => {
      if (this.stopped || !this.mixer) return;
      this.mixer.onAdded = null;
      pageLog("first audio stream — recording started");
      this.startRecorder(this.mixer).catch((err) => { pageLog(`the recorder did not start: ${messageOf(err)}`); });
    };
    this.mixer.start();
  }

  /** Stop the recorder (its final chunk is handed over), then the mix. */
  async stop(): Promise<void> {
    this.stopped = true;
    if (this.watch) { clearInterval(this.watch); this.watch = null; }
    this.wake?.();
    await this.starting?.catch(() => { /* start() has reported it */ });
    await this.restarting;
    const { chunker, starting } = this;
    const seq = chunker?.nextSeq ?? this.nextSeq;
    if (chunker?.getMediaRecorder()?.state === "recording") {
      await chunker.stop();
    } else if (starting && seq > 0) {
      // Nothing was being recorded when the meeting ended: close the recording and say so.
      const stopped = this.outage ?? { atMs: chunker?.lastDataAt ?? Date.now(), reason: "recorder_stopped" };
      try { await this.opts.onChunk({ base64: "", chunkSeq: seq, isFinal: true, mimeType: "audio/webm", stopped }); }
      catch (err) { pageLog(`final chunk callback failed: ${messageOf(err)}`); }
    }
    this.chunker = null;
    this.starting = null;
    this.dropMixer();
  }

  // ── The mix and the recorder ────────────────────────────────────────────────

  private newMixer(deviceless: boolean): DynamicAudioMixer {
    const mixer: DynamicAudioMixer = new DynamicAudioMixer({
      deviceless,
      intervalMs: this.intervalMs,
      // The meeting is closing: get the last seconds out before the page goes away.
      onEmpty: () => this.chunker?.flush(),
      onError: () => {
        if (this.mixer !== mixer || this.stopped) return;
        if (this.starting) this.fail("audio_context_error", Date.now());
        else setTimeout(() => { if (this.mixer === mixer && !this.stopped && !this.starting) this.replaceIdleMixer(mixer); }, this.intervalMs);
      },
    });
    return mixer;
  }

  private dropMixer(): void {
    this.mixer?.stop();
    this.mixer = null;
  }

  /** The context failed while still waiting for the first audio: nothing is lost, wait with a new one. */
  private replaceIdleMixer(old: DynamicAudioMixer): void {
    pageLog("audio context failed before the first audio — replaced");
    const mixer = this.mixer = this.newMixer(true);
    mixer.onAdded = old.onAdded;
    old.onAdded = null;
    old.stop();
    if (mixer.onAdded) mixer.start();
  }

  private newChunker(stream: MediaStream, part?: RecordingPart): MediaRecorderChunker {
    const chunker: MediaRecorderChunker = new MediaRecorderChunker({
      stream,
      timesliceMs: this.timesliceMs,
      onChunk: this.opts.onChunk,
      onStarted: this.opts.onStarted,
      firstSeq: part?.firstSeq,
      part,
      onFailure: (reason) => { if (this.chunker === chunker) this.fail(reason, Date.now()); },
      finalStopped: () => {
        if (this.outage && !chunker.producedData) return this.outage;
        return Date.now() - chunker.lastDataAt > 2 * this.timesliceMs ? { atMs: chunker.lastDataAt, reason: "recorder_stalled" } : undefined;
      },
    });
    return chunker;
  }

  private startRecorder(mixer: DynamicAudioMixer): Promise<void> {
    if (this.starting) return this.starting;
    this.chunker = this.newChunker(mixer.stream);
    this.starting = this.chunker.start();
    this.startWatch();
    return this.starting;
  }

  // ── Keeping it going ────────────────────────────────────────────────────────

  /** Look on every scan interval whether the page plays, the mix renders and chunks arrive. */
  private startWatch(): void {
    if (this.watch) return;
    const contextLimitMs = Math.max(5000, 2 * this.intervalMs);
    const chunkLimitMs = Math.max(3 * this.timesliceMs, 2 * this.intervalMs);
    let tickAt = Date.now();
    this.watch = setInterval(() => {
      const now = Date.now();
      const late = now - tickAt > 3 * this.intervalMs;
      tickAt = now;
      const { mixer, chunker } = this;
      if (this.stopped || this.restarting || !mixer || !chunker) return;
      const rendering = mixer.isRendering();
      if (late) {
        // The page itself was frozen: nothing can be read from clocks that did not run.
        mixer.aliveAt = now;
        chunker.lastDataAt = now;
        return;
      }
      if (chunker.producedData) { this.attempts = 0; this.outage = null; }
      if (playbackFailed()) this.fail("audio_playback_error", now);
      else if (!rendering && now - mixer.aliveAt > contextLimitMs) this.fail("audio_context_stalled", mixer.aliveAt);
      else if (now - chunker.lastDataAt > chunkLimitMs) this.fail("recorder_stalled", chunker.lastDataAt);
    }, this.intervalMs);
  }

  /** The recorder stopped delivering at `atMs`. Replace it, unless that is already under way. */
  private fail(reason: string, atMs: number): void {
    if (this.stopped || this.restarting) return;
    pageLog(`recording interrupted (${reason}) — restarting the recorder`);
    this.restarting = this.restart({ atMs, reason })
      .catch((err) => { pageLog(`restart failed: ${messageOf(err)}`); })
      .finally(() => { this.restarting = null; });
  }

  private async restart(failure: Outage): Promise<void> {
    await this.retireRecorder(failure);
    this.dropMixer();
    while (!this.stopped) {
      if (this.attempts > 0) {
        await this.wait(Math.min(this.intervalMs * 2 ** (this.attempts - 1), MAX_RESTART_WAIT_MS));
        if (this.stopped) return;
      }
      this.attempts++;
      try {
        if (await this.tryRestart()) return;
      } catch (err) {
        pageLog(`restart attempt ${this.attempts} failed: ${messageOf(err)}`);
      }
      this.dropMixer();
    }
  }

  /** Take the failed recorder out: note where its chunks ended and since when nothing is recorded. */
  private async retireRecorder(failure: Outage): Promise<void> {
    const old = this.chunker;
    if (old) {
      if (old.producedData) this.attempts = 0;
      await old.retire();
      this.nextSeq = old.nextSeq;
      // A recorder that never delivered extends the outage before it; one that did starts a new one.
      if (old.producedData) this.outage = failure;
      else this.outage ??= { atMs: old.lastDataAt, reason: failure.reason };
      this.chunker = null;
    }
    this.outage ??= failure;
  }

  /** One attempt to record again. True when a recorder runs. */
  private async tryRestart(): Promise<boolean> {
    if (this.attempts === 1) await new Promise((r) => setTimeout(r, FAILURE_SPREAD_MS));
    if (!(await revivePlayback())) throw new Error("the page's audio playback is still failing");
    if (this.stopped) return false;
    // The output device is what usually failed, so try first without one, then with it.
    const mixer = this.mixer = this.newMixer(this.attempts % 2 === 1);
    mixer.start();
    const { atMs, reason } = this.outage!;
    const chunker = this.newChunker(mixer.stream, { firstSeq: this.nextSeq, startedAtMs: Date.now(), stoppedAtMs: atMs, reason });
    await chunker.start();
    if (chunker.getMediaRecorder()?.state !== "recording") return false;
    this.chunker = chunker;
    pageLog(`recorder restarted (attempt ${this.attempts}, chunks continue at ${this.nextSeq})`);
    return true;
  }

  private async wait(ms: number): Promise<void> {
    await new Promise<void>((resolve) => { this.wake = resolve; setTimeout(resolve, ms); });
    this.wake = null;
  }
}
