/**
 * The recorder loop: a MediaRecorder over one stream, each timeslice handed to `onChunk` as base64, and one
 * final empty chunk on stop.
 */
import { InitSegmentKeeper } from "./init-segment.js";
import { pageLog } from "./page-log.js";
import type { Outage, RecordingChunk, RecordingPart, RecordingTap, RecordingTapOptions } from "./types.js";

export interface MediaRecorderChunkerOptions extends RecordingTapOptions {
  /** The stream to record. */
  stream: MediaStream;
  /** Sequence number of the first chunk (default 0): a restarted recorder continues the sequence. */
  firstSeq?: number;
  /** The restart this recorder belongs to; stamped on each of its chunks. */
  part?: RecordingPart;
  /** Called when the recorder errors or stops without stop() having been called. With it set, such a
   *  stop emits no final chunk: the owner decides whether the recording goes on. */
  onFailure?: (reason: string) => void;
  /** Asked when the final chunk is emitted: since when nothing was being recorded, if so. */
  finalStopped?: () => Outage | undefined;
}

/** Tried in this order; the first the browser supports is used. */
const MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/ogg"];

export const DEFAULT_TIMESLICE_MS = 15000;
/** stop() resolves after this long even if the final chunk was not handed over. */
const FINAL_CHUNK_WAIT_MS = 10000;
/** How long the final chunk waits for the one before it. */
const TAIL_WAIT_MS = 5000;

const messageOf = (err: any): string => String(err?.message || err);
const sleep = (ms: number) => new Promise<void>((resolve) => { setTimeout(resolve, ms); });

export class MediaRecorderChunker implements RecordingTap {
  private recorder: MediaRecorder | null = null;
  private seq: number;
  private mimeType = "audio/webm";
  private readonly initSegment = new InitSegmentKeeper();
  private readonly inFlight = new Set<Promise<void>>();
  private onStopHandled: (() => void) | null = null;
  private stopRequested = false;
  /** The owner is replacing this recorder, so it emits no final chunk. */
  private retiring = false;
  /** retire() has returned: the next sequence numbers belong to the next recorder. */
  private closed = false;
  /** Epoch ms of the last chunk with audio (before the first one: when recording started). */
  lastDataAt = Date.now();
  /** True once this recorder produced a chunk with audio. */
  producedData = false;

  constructor(private readonly opts: MediaRecorderChunkerOptions) {
    this.seq = opts.firstSeq ?? 0;
  }

  /** The sequence number the next chunk would get. */
  get nextSeq(): number { return this.seq; }

  /** The underlying recorder; null until start(). */
  getMediaRecorder(): MediaRecorder | null {
    return this.recorder;
  }

  /** Create the recorder and start it. When the browser refuses one it logs and does not start. */
  async start(): Promise<void> {
    if (this.recorder) {
      pageLog("start() called twice — ignoring");
      return;
    }
    const mimeType = supportedMimeType();
    let recorder: MediaRecorder;
    try {
      recorder = new MediaRecorder(this.opts.stream, mimeType ? { mimeType } : undefined);
    } catch (err) {
      pageLog(`Failed to construct MediaRecorder: ${messageOf(err)}`);
      return;
    }
    this.recorder = recorder;
    this.mimeType = recorder.mimeType || mimeType || this.mimeType;

    recorder.onstart = () => {
      this.lastDataAt = Date.now();
      if (this.opts.part) this.opts.part.startedAtMs = this.lastDataAt;
      try { this.opts.onStarted?.(); } catch { /* the host's handler must not stop the recording */ }
    };
    recorder.onerror = (event: any) => {
      pageLog(`MediaRecorder error: ${event?.error?.name || event?.type || "unknown"}`);
      if (!this.stopRequested) this.opts.onFailure?.("recorder_error");
    };
    recorder.ondataavailable = (event: BlobEvent) => {
      const sent = this.onData(event.data).finally(() => { this.inFlight.delete(sent); });
      this.inFlight.add(sent);
    };
    recorder.onstop = () => this.onStop();

    const timesliceMs = this.opts.timesliceMs ?? DEFAULT_TIMESLICE_MS;
    recorder.start(timesliceMs);
    pageLog(`MediaRecorder started (${this.mimeType}, timeslice=${timesliceMs}ms)`);
  }

  /** Cut a chunk now from what is buffered, without stopping. For when the meeting's audio ends: the page
   *  may be gone before the next chunk is due, and the last seconds with it. */
  flush(): void {
    try { if (this.recorder?.state === "recording") this.recorder.requestData(); }
    catch (err) { pageLog(`flush() requestData failed: ${messageOf(err)}`); }
  }

  /** Stop the recorder and wait until the final chunk has been handed over. */
  async stop(): Promise<void> {
    this.stopRequested = true;
    if (!this.recorder) { pageLog("stop() before start() — ignoring"); return; }
    if (this.recorder.state === "inactive") { pageLog("recorder already inactive"); return; }
    if (!(await this.stopRecorder(FINAL_CHUNK_WAIT_MS))) pageLog("final chunk timeout — resolving");
  }

  /**
   * Stop because another recorder takes over: the buffered tail is still handed over, no final chunk is.
   * Bounded, since the recorder being replaced may be the thing that is broken. Once this resolves,
   * `nextSeq` is fixed and a late chunk is dropped.
   */
  async retire(timeoutMs = 2000): Promise<void> {
    this.retiring = true;
    this.stopRequested = true;
    if (this.recorder && this.recorder.state !== "inactive") await this.stopRecorder(timeoutMs);
    this.closed = true;
    // Chunks already taken reach the host first, so the sequence stays in order.
    await this.settleInFlight(timeoutMs);
  }

  /** Stop the recorder and wait, bounded, until onStop has run. False when it did not in time. */
  private async stopRecorder(timeoutMs: number): Promise<boolean> {
    const handled = new Promise<boolean>((resolve) => { this.onStopHandled = () => resolve(true); });
    try { this.recorder!.stop(); } catch (err) { pageLog(`recorder.stop() threw: ${messageOf(err)}`); }
    const inTime = await Promise.race([handled, sleep(timeoutMs).then(() => false)]);
    this.onStopHandled = null;
    return inTime;
  }

  /** One timeslice: number it, make sure the WebM header is delivered, encode it, hand it over. */
  private async onData(data: Blob | undefined): Promise<void> {
    if (this.closed) return;
    if (!data?.size) {
      pageLog("dataavailable fired with empty data (skipping)");
      return;
    }
    this.lastDataAt = Date.now();
    this.producedData = true;
    const seq = this.seq++;
    try {
      const chunk = new Uint8Array(await data.arrayBuffer());
      const { bytes, carriesHeader, reattached } = this.initSegment.prepare(chunk);
      if (reattached) pageLog(`chunk ${seq} re-attached the WebM header (${bytes.length - chunk.length}B) — chunk 0 was lost`);
      const base64 = toBase64(bytes);
      pageLog(`chunk ${seq} (${bytes.length} bytes)`);
      const { part } = this.opts;
      const taken = await this.handOver({ base64, chunkSeq: seq, isFinal: false, mimeType: this.mimeType, ...(part && { part }) });
      if (!taken && carriesHeader) this.initSegment.notDelivered();
    } catch (err) {
      pageLog(`chunk ${seq} encode FAILED: ${messageOf(err)}`);
    }
  }

  private async handOver(chunk: RecordingChunk): Promise<boolean> {
    try {
      const taken = await this.opts.onChunk(chunk);
      if (!taken) pageLog(`chunk ${chunk.chunkSeq} not taken by the host`);
      return taken;
    } catch (err) {
      pageLog(`chunk ${chunk.chunkSeq} callback threw: ${messageOf(err)}`);
      return false;
    }
  }

  private async onStop(): Promise<void> {
    if (!this.retiring) {
      if (!this.stopRequested && this.opts.onFailure) {
        pageLog("MediaRecorder stopped by itself");
        this.opts.onFailure("recorder_stopped");
        return;
      }
      await this.sendFinalChunk();
    }
    this.onStopHandled?.();
  }

  /** The empty chunk that tells the receiver the recording is complete. */
  private async sendFinalChunk(): Promise<void> {
    try {
      const stopped = this.opts.finalStopped?.();
      // The tail is still being encoded when the recorder reports its stop; the final chunk comes after it.
      await this.settleInFlight(TAIL_WAIT_MS);
      const chunkSeq = this.seq++;
      await this.opts.onChunk({ base64: "", chunkSeq, isFinal: true, mimeType: this.mimeType, ...(stopped && { stopped }) });
      pageLog(`final chunk emitted (seq=${chunkSeq})`);
    } catch (err) {
      pageLog(`final chunk callback failed: ${messageOf(err)}`);
    }
  }

  /** Wait, bounded, until the chunks already taken have reached the host. */
  private async settleInFlight(timeoutMs: number): Promise<void> {
    if (this.inFlight.size > 0) await Promise.race([Promise.allSettled([...this.inFlight]), sleep(timeoutMs)]);
  }
}

function supportedMimeType(): string | undefined {
  return MIME_CANDIDATES.find((mime) => {
    try { return !!(window as any).MediaRecorder?.isTypeSupported?.(mime); } catch { return false; }
  });
}

/** Bytes as base64, in slices small enough for String.fromCharCode. */
function toBase64(bytes: Uint8Array): string {
  const SLICE = 0x8000;
  let binary = "";
  for (let i = 0; i < bytes.length; i += SLICE) binary += String.fromCharCode(...bytes.subarray(i, i + SLICE));
  return btoa(binary);
}
