/**
 * @vexa/record-chunker — the shared browser MediaRecorder driver.
 *
 * Runs in browser context. Wraps a MediaRecorder over a combined audio
 * MediaStream, encodes each timeslice to base64, and hands it to an injected
 * `onChunk` callback (the recording.v1 chunk shape). On stop it emits one final
 * chunk with `isFinal: true`. NO master assembly here — the master is built
 * server-side (meeting-api `recording_finalizer.py`) from the chunk_seq sequence.
 *
 * Both lane recording taps use this once: `@vexa/gmeet-capture` (gmeet) and
 * `@vexa/mixed-capture-core` (mixed/teams). The combine-the-audio step differs
 * per lane (gmeet builds a combined stream from its media elements; mixed
 * already has one mixed stream) — that lives in each lane; the MediaRecorder
 * loop is identical and lives here.
 *
 * No fallbacks: if `onChunk` throws or returns false we splice the chunk anyway
 * and log (the server-side reconciler re-fetches via the chunk_seq contract);
 * if no supported mimeType exists we log and refuse to start.
 */

/** One recording chunk, ready for upload. Mirrors the recording.v1 wire shape. */
export interface RecordingChunk {
  base64: string;
  chunkSeq: number;
  isFinal: boolean;
  mimeType: string;
  /** Set on every chunk recorded after the recorder was restarted: which part of the recording it
   *  belongs to. A part is a complete webm of its own (own header, timestamps from zero). */
  part?: RecordingPart;
  /** Set on the final chunk when no audio was being recorded at the end: since when, and why. */
  stopped?: { atMs: number; reason: string };
}

/** One restart of the recorder inside a recording. Times are epoch ms on the page's clock. */
export interface RecordingPart {
  /** Sequence number of the part's first chunk. */
  firstSeq: number;
  /** Zero of the part's own timeline (its MediaRecorder's onstart). */
  startedAtMs: number;
  /** When the audio before it stopped being recorded; the time up to `startedAtMs` is missing. */
  stoppedAtMs: number;
  /** What stopped it: `audio_context_error`, `audio_context_stalled`, `recorder_error`, ... */
  reason: string;
}

/** A lane recording tap — what `createGmeetRecordingTap` / `createMixedRecordingTap` return. */
export interface RecordingTap {
  start(): Promise<void>;
  stop(): Promise<void>;
}

/** Options a host passes to a lane recording tap. */
export interface RecordingTapOptions {
  /** MediaRecorder timeslice in ms (default 15000 — matches the WAV chunk size). */
  timesliceMs?: number;
  /** Receives each chunk. Return false / throw → the chunk is spliced anyway (reconciler re-fetches). */
  onChunk: (chunk: RecordingChunk) => Promise<boolean> | boolean;
  /** Fired ONCE on MediaRecorder.onstart — t=0 of the master (segment↔audio alignment). */
  onStarted?: () => void;
}

export interface MediaRecorderChunkerOptions extends RecordingTapOptions {
  /** Combined audio stream to record (lane-built). */
  stream: MediaStream;
  /** Sequence number of the first chunk (default 0): a restarted recorder continues the sequence. */
  firstSeq?: number;
  /** The restart this recorder belongs to; stamped on each of its chunks. */
  part?: RecordingPart;
  /** Fired when the MediaRecorder errors or stops without stop() having been called. With it set,
   *  such a stop emits no final chunk: the owner decides whether the recording goes on. */
  onFailure?: (reason: string) => void;
  /** Asked when the final chunk is emitted: since when nothing was being recorded, if so. */
  finalStopped?: () => { atMs: number; reason: string } | undefined;
}

const BUFFER_CAP = 10;

/** The 4-byte EBML magic every valid webm/Matroska stream starts with (`1a 45 df a3`). */
const EBML_MAGIC = [0x1a, 0x45, 0xdf, 0xa3];

/** True when `bytes` begins with the EBML header (i.e. it is a self-describing webm init segment,
 *  not a cluster-only continuation chunk). */
function isWebmHeader(bytes: Uint8Array): boolean {
  return bytes.length >= 4 && EBML_MAGIC.every((b, i) => bytes[i] === b);
}

const blog = (msg: string) => { try { (window as any).logBot?.(msg); } catch { /* */ } };

/**
 * Drives a MediaRecorder over `stream`, emitting base64 chunks via `onChunk`.
 * Lifecycle: start() → chunks per timeslice → stop() resolves AFTER the final
 * chunk callback completes.
 */
export class MediaRecorderChunker implements RecordingTap {
  private opts: MediaRecorderChunkerOptions;
  private recorder: MediaRecorder | null = null;
  private chunkSeq: number;
  private pending: Blob[] = [];
  private resolveFinalChunk: (() => void) | null = null;
  private mimeType = "audio/webm";
  /**
   * The webm EBML init segment retained from the FIRST self-describing blob (chunk 0:
   * `1a 45 df a3` EBML + Segment + Tracks + first Cluster). Held so it can be re-attached to a
   * later surviving chunk when chunk 0's own delivery fails over the page→Node base64 bridge;
   * without it the assembler would build a headerless (mid-Matroska `43 b6 75 …`) master from the
   * cluster-only survivors, which no player accepts. */
  private initSegment: Uint8Array | null = null;
  /** False until a chunk carrying the EBML header has been ACK'd by `onChunk` (returned truthy). */
  private initSegmentDelivered = false;
  private stopRequested = false;
  /** Set by retire(): the owner is replacing this recorder, so it emits no final chunk. */
  private retiring = false;
  /** True once retire() has returned: its sequence numbers now belong to the next recorder. */
  private closed = false;
  private inFlight = new Set<Promise<void>>();
  /** Epoch ms of the last non-empty chunk (before the first one: when recording started). */
  lastDataAt = Date.now();
  /** True once this recorder produced a non-empty chunk. */
  producedData = false;

  constructor(opts: MediaRecorderChunkerOptions) {
    this.opts = opts;
    this.chunkSeq = opts.firstSeq ?? 0;
  }

  /** The sequence number the next chunk would get. */
  get nextSeq(): number { return this.chunkSeq; }

  /** The underlying MediaRecorder (null until start()). */
  getMediaRecorder(): MediaRecorder | null {
    return this.recorder;
  }

  /** Force the recorder to emit a chunk NOW with everything buffered since the last timeslice —
   *  without stopping. The tail-loss fix: on eviction Zoom navigates the page away (destroying the
   *  recorder) before the next timeslice boundary, so the last partial (the final few seconds of
   *  speech) never becomes a chunk. Flushing at the earliest end-signal (the mix going silent) turns
   *  that partial into a real, immediately-uploaded chunk before the context dies. Idempotent + safe. */
  flush(): void {
    try { if (this.recorder && this.recorder.state === "recording") this.recorder.requestData(); }
    catch (err: any) { blog(`[record-chunker] flush() requestData failed: ${err?.message || err}`); }
  }

  async start(): Promise<void> {
    if (this.recorder) {
      blog("[record-chunker] start() called twice — ignoring");
      return;
    }

    // Pick the best supported mimeType. No fallback beyond the candidate list.
    const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/ogg"];
    let chosen = "";
    for (const mime of candidates) {
      try {
        if ((window as any).MediaRecorder?.isTypeSupported?.(mime)) { chosen = mime; break; }
      } catch { /* */ }
    }

    let recorder: MediaRecorder;
    try {
      recorder = chosen
        ? new MediaRecorder(this.opts.stream, { mimeType: chosen })
        : new MediaRecorder(this.opts.stream);
    } catch (err: any) {
      blog(`[record-chunker] Failed to construct MediaRecorder: ${err?.message || err}`);
      return;
    }

    this.recorder = recorder;
    this.mimeType = recorder.mimeType || chosen || "audio/webm";

    // t=0 of the master — listeners align segment timestamps to audio origin.
    recorder.onstart = () => {
      this.lastDataAt = Date.now();
      if (this.opts.part) this.opts.part.startedAtMs = this.lastDataAt;
      try { this.opts.onStarted?.(); } catch { /* */ }
    };
    recorder.onerror = (event: any) => {
      blog(`[record-chunker] MediaRecorder error: ${event?.error?.name || event?.type || "unknown"}`);
      if (!this.stopRequested) this.opts.onFailure?.("recorder_error");
    };

    const onData = async (event: BlobEvent): Promise<void> => {
      if (this.closed) return;
      if (!(event.data && event.data.size > 0)) {
        blog("[record-chunker] dataavailable fired with empty data (skipping)");
        return;
      }

      this.lastDataAt = Date.now();
      this.producedData = true;

      // Defensive buffer + cap — successful callbacks splice; the cap should
      // never trip in normal operation (the reconciler re-fetches if it does).
      this.pending.push(event.data);
      if (this.pending.length > BUFFER_CAP) {
        const dropped = this.pending.shift();
        blog(`[record-chunker] WARN buffer exceeded cap ${BUFFER_CAP}, dropped oldest (${dropped?.size ?? 0} bytes); reconciler will re-fetch`);
      }

      const seq = this.chunkSeq;
      this.chunkSeq = seq + 1;

      try {
        const arrBuffer = await event.data.arrayBuffer();
        let bytes = new Uint8Array(arrBuffer);

        // Retain the EBML init segment from the FIRST self-describing blob. webm/Matroska always
        // starts with `1a 45 df a3`; MediaRecorder puts EBML + Segment + Tracks in chunk 0.
        if (!this.initSegment && isWebmHeader(bytes)) this.initSegment = bytes;

        // If the init segment has NOT yet been delivered (chunk 0's own send failed over the
        // bridge) and THIS chunk is cluster-only, PREPEND the retained header so the master is
        // never assembled headerless. The byte-concat codec keeps this valid: a chunk that is
        // [EBML init][cluster] is exactly what a self-describing chunk 0 looks like.
        if (this.initSegment && !this.initSegmentDelivered && !isWebmHeader(bytes)) {
          const merged = new Uint8Array(this.initSegment.length + bytes.length);
          merged.set(this.initSegment, 0);
          merged.set(bytes, this.initSegment.length);
          bytes = merged;
          blog(`[record-chunker] chunk ${seq} re-attached EBML init segment (${this.initSegment.length}B) — chunk 0 delivery was lost`);
        }

        const carriesHeader = isWebmHeader(bytes);
        // OPTIMISTICALLY mark the init segment delivered the moment a header-bearing chunk is
        // DISPATCHED (not after its await resolves), so a chunk emitted while chunk 0 is still
        // in flight does not redundantly re-attach the header. On a confirmed failure below we
        // clear the flag again so the NEXT surviving chunk carries the retained init segment.
        if (carriesHeader) this.initSegmentDelivered = true;

        let binary = "";
        const encodeChunkSize = 0x8000;
        for (let i = 0; i < bytes.length; i += encodeChunkSize) {
          binary += String.fromCharCode(...bytes.subarray(i, i + encodeChunkSize));
        }
        const base64 = btoa(binary);
        blog(`[record-chunker] chunk ${seq} (${bytes.length} bytes)`);
        try {
          const ok = await this.opts.onChunk({ base64, chunkSeq: seq, isFinal: false, mimeType: this.mimeType, ...(this.opts.part ? { part: this.opts.part } : {}) });
          // A header-bearing chunk that the sink REJECTED is not delivered — clear the flag so the
          // retained init segment is re-attached to the next surviving (cluster-only) chunk.
          if (!ok && carriesHeader) this.initSegmentDelivered = false;
          if (!ok) blog(`[record-chunker] chunk ${seq} callback returned false — sink rejected; reconciler will re-fetch`);
        } catch (cbErr: any) {
          if (carriesHeader) this.initSegmentDelivered = false;
          blog(`[record-chunker] chunk ${seq} callback threw: ${cbErr?.message || cbErr}; reconciler will re-fetch`);
        } finally {
          const idx = this.pending.indexOf(event.data);
          if (idx >= 0) this.pending.splice(idx, 1);
        }
      } catch (err: any) {
        const idx = this.pending.indexOf(event.data);
        if (idx >= 0) this.pending.splice(idx, 1);
        blog(`[record-chunker] chunk ${seq} encode FAILED: ${err?.message || err}; spliced`);
      }
    };
    recorder.ondataavailable = (event: BlobEvent) => {
      const sent = onData(event).finally(() => { this.inFlight.delete(sent); });
      this.inFlight.add(sent);
    };

    recorder.onstop = async () => {
      if (this.retiring) {
        if (this.resolveFinalChunk) { this.resolveFinalChunk(); this.resolveFinalChunk = null; }
        return;
      }
      if (!this.stopRequested && this.opts.onFailure) {
        blog("[record-chunker] MediaRecorder stopped by itself");
        this.opts.onFailure("recorder_stopped");
        return;
      }
      // Final chunk (empty body OK — server treats isFinal=true as the COMPLETED signal).
      try {
        const stopped = this.opts.finalStopped?.();
        // The tail chunk is still being encoded when onstop fires; the final signal comes after it.
        await this.settleInFlight(5000);
        const finalSeq = this.chunkSeq;
        this.chunkSeq = finalSeq + 1;
        await this.opts.onChunk({ base64: "", chunkSeq: finalSeq, isFinal: true, mimeType: this.mimeType, ...(stopped ? { stopped } : {}) });
        blog(`[record-chunker] final chunk emitted (seq=${finalSeq})`);
      } catch (err: any) {
        blog(`[record-chunker] final chunk callback failed: ${err?.message || err}`);
      } finally {
        if (this.resolveFinalChunk) { this.resolveFinalChunk(); this.resolveFinalChunk = null; }
      }
    };

    recorder.start(this.opts.timesliceMs ?? 15000);
    blog(`[record-chunker] MediaRecorder started (${this.mimeType}, timeslice=${this.opts.timesliceMs ?? 15000}ms)`);
  }

  /** Stop recording because another recorder takes over: the buffered tail is still delivered, no
   *  final chunk is. Bounded, since the recorder being replaced may be the thing that is broken.
   *  Once this resolves, `nextSeq` is fixed and a late chunk is dropped. */
  async retire(timeoutMs = 2000): Promise<void> {
    this.retiring = true;
    this.stopRequested = true;
    if (this.recorder && this.recorder.state !== "inactive") {
      const stopped = new Promise<void>((resolve) => { this.resolveFinalChunk = resolve; });
      try { this.recorder.stop(); } catch (err: any) { blog(`[record-chunker] recorder.stop() threw: ${err?.message || err}`); }
      await Promise.race([stopped, new Promise<void>((r) => setTimeout(r, timeoutMs))]);
      this.resolveFinalChunk = null;
    }
    this.closed = true;
    // Let chunks already taken reach the sink first, so the sequence stays in order.
    await this.settleInFlight(timeoutMs);
  }

  /** Wait (bounded) until the chunks already taken have reached the sink. */
  private async settleInFlight(timeoutMs: number): Promise<void> {
    if (this.inFlight.size === 0) return;
    await Promise.race([Promise.allSettled([...this.inFlight]), new Promise<void>((r) => setTimeout(r, timeoutMs))]);
  }

  async stop(): Promise<void> {
    this.stopRequested = true;
    if (!this.recorder) { blog("[record-chunker] stop() before start() — ignoring"); return; }
    if (this.recorder.state === "inactive") { blog("[record-chunker] recorder already inactive"); return; }

    const finalChunkPromise = new Promise<void>((resolve) => {
      this.resolveFinalChunk = resolve;
      setTimeout(() => {
        if (this.resolveFinalChunk) {
          blog("[record-chunker] final chunk timeout — resolving");
          this.resolveFinalChunk(); this.resolveFinalChunk = null;
        }
      }, 10000);
    });

    try { this.recorder.stop(); }
    catch (err: any) { blog(`[record-chunker] recorder.stop() threw: ${err?.message || err}`); }

    await finalChunkPromise;
  }
}

// ───────────────────────────────────────────────────────────────────────
// createRecordingTap — the full browser recording tap (generic, all platforms)
// ───────────────────────────────────────────────────────────────────────

/** One element's audio. `mirror`: the element was injected by the remote-audio hook and its stream
 *  holds a single remote track, which the page may also play from a stream of its own. */
interface PageAudio { stream: MediaStream; mirror: boolean }

const liveTracks = (s: MediaStream): MediaStreamTrack[] => s.getAudioTracks().filter((t) => t.readyState === "live");

/**
 * Every on-page audio-bearing MediaStream that is CURRENTLY producing audio (has a `live` track).
 * Prefers `srcObject`; falls back to a captureStream() cached on the element (a fresh captureStream()
 * each scan would mint a new stream id, defeating the mixer's dedup and leaking source nodes). Deduped
 * downstream by stream id. Platform-agnostic — a recording grabs every audio element on the page.
 */
function collectAudioStreams(): PageAudio[] {
  const els = Array.from(document.querySelectorAll("audio, video")) as any[];
  const out: PageAudio[] = [];
  for (const el of els) {
    try {
      let s: MediaStream | null = el.srcObject instanceof MediaStream ? el.srcObject : null;
      if (!s) {
        const cap: unknown =
          el.__vexaRecCapStream instanceof MediaStream ? el.__vexaRecCapStream :
          typeof el.captureStream === "function" ? el.captureStream() :
          typeof el.mozCaptureStream === "function" ? el.mozCaptureStream() : null;
        if (cap instanceof MediaStream) { el.__vexaRecCapStream = cap; s = cap; }
      }
      // Only LIVE audio: an element lingering with an ENDED track must not re-enter the mix (it would
      // reconnect a dead source every scan and oscillate against the prune below).
      if (s && liveTracks(s).length > 0) out.push({ stream: s, mirror: el.dataset?.vexaInjected === "true" });
    } catch { /* not probeable; skip */ }
  }
  return out;
}

/** The page's elements that play a live audio stream. */
function liveAudioElements(): HTMLMediaElement[] {
  return (Array.from(document.querySelectorAll("audio, video")) as HTMLMediaElement[]).filter((el) => {
    const s = el.srcObject;
    return s instanceof MediaStream && s.getAudioTracks().some((t) => t.readyState === "live");
  });
}

/**
 * Whether the page's remote audio is dead at the source. WebRTC audio is decoded only as fast as an
 * element plays it out. When the output device fails, every playing element stops with an error, and a
 * tap on its stream reads silence from then on, whatever context it uses.
 */
export function playbackFailed(): boolean {
  const els = liveAudioElements();
  const plays = (el: HTMLMediaElement) => !el.error && !el.paused && !notHeardYet(el);
  return els.some((el) => el.error || notHeardYet(el)) && !els.some(plays);
}

/** Elements started again. load() clears the error at once, long before a dead device fails them
 *  again, so an element counts as playing only when its clock has moved. */
const startedAgain = new WeakSet<HTMLMediaElement>();
function notHeardYet(el: HTMLMediaElement): boolean {
  if (!startedAgain.has(el)) return false;
  if (el.error || el.paused || !(el.currentTime > 0)) return true;
  startedAgain.delete(el);
  return false;
}

/** Start the failed elements again. True once remote audio is playing (or none had failed). */
export async function revivePlayback(timeoutMs = 1500): Promise<boolean> {
  if (!playbackFailed()) return true;
  for (const el of liveAudioElements()) {
    if (!el.error && !(startedAgain.has(el) && el.paused)) continue;
    startedAgain.add(el);
    try { el.load(); el.play()?.catch?.(() => { /* checked below */ }); } catch { /* checked below */ }
  }
  for (const until = Date.now() + timeoutMs; Date.now() < until;) {
    await new Promise((r) => setTimeout(r, 100));
    if (!playbackFailed()) return true;
  }
  return false;
}

/** A context at the default sample rate. `deviceless` asks for one that renders on a timer instead of
 *  an output device, so it works while the device does not; ignored where unsupported. */
function newAudioContext(deviceless: boolean): AudioContext {
  if (deviceless) {
    try { return new AudioContext({ sinkId: { type: "none" } } as AudioContextOptions); }
    catch { /* unsupported: use the default device */ }
  }
  return new AudioContext();
}

/**
 * A LIVE audio mix that FOLLOWS the meeting. One AudioContext destination that a periodic rescan keeps
 * wired to every current on-page audio stream: it connects newly-appearing streams and prunes ones whose
 * tracks have ended. Zoom/Teams deliver each participant as a separate WebRTC track and churn them
 * constantly (each new track is mirrored into a fresh injected <audio> by @vexa/mixed-capture-core's
 * hook) — so a ONE-TIME combine records silence the moment the originally-captured tracks end. Recording
 * `dest.stream` (a STABLE handle whose sources come and go underneath) keeps the mix complete for the
 * whole meeting. Full sample rate — deliberately NOT the 16 kHz transcription mix.
 */
class DynamicAudioMixer {
  private ctx: AudioContext;
  private dest: MediaStreamAudioDestinationNode;
  private sources = new Map<string, PageAudio & { node: MediaStreamAudioSourceNode }>();
  private timer: ReturnType<typeof setInterval> | null = null;
  /** Fired when the live-source count falls to 0 (all participant tracks ended — the meeting is
   *  closing). The recording host uses it to flush the recorder's buffered tail before the page dies. */
  private onEmpty: (() => void) | null;

  /** Fired when a stream is connected (the live-source count rose). The tap uses it to start the
   *  recorder on the meeting's FIRST audio when that audio arrives after the initial wait. */
  onAdded: (() => void) | null = null;
  private intervalMs: number;
  private stopped = false;
  private lastTime = -1;
  /** Epoch ms at which the context was last seen rendering. */
  aliveAt = Date.now();

  constructor(onEmpty?: () => void, intervalMs = 2000, opts: { deviceless?: boolean; onError?: () => void } = {}) {
    this.ctx = newAudioContext(!!opts.deviceless);   // default (full) sample rate — NOT the 16 kHz transcription mix
    this.ctx.resume?.()?.catch?.(() => { /* checked by isRendering() */ });
    // Fired when the audio device or the renderer fails. The context renders nothing from then on.
    this.ctx.addEventListener?.("error", () => { if (!this.stopped) opts.onError?.(); });
    this.dest = this.ctx.createMediaStreamDestination();
    this.onEmpty = onEmpty ?? null;
    this.intervalMs = intervalMs;
  }

  get stream(): MediaStream { return this.dest.stream; }
  get connectedCount(): number { return this.sources.size; }

  /** Whether the context has rendered audio since the last call; asks a suspended one to resume. */
  isRendering(): boolean {
    const state = this.ctx.state as string | undefined;
    if (state !== undefined && state !== "running") {
      if (state !== "closed") this.ctx.resume?.()?.catch?.(() => { /* */ });
      return false;
    }
    const t = this.ctx.currentTime;
    if (typeof t === "number") {
      if (t === this.lastTime) return false;
      this.lastTime = t;
    }
    this.aliveAt = Date.now();
    return true;
  }

  /** True for a page stream whose every live track a connected mirror already carries. The two
   *  streams have different ids, so without this the same track would be in the mix twice. */
  private carriedByMirrors({ stream, mirror }: PageAudio): boolean {
    if (mirror) return false;
    const live = liveTracks(stream);
    return live.length > 0 && live.every((t) => [...this.sources.values()]
      .some((e) => e.mirror && liveTracks(e.stream).includes(t)));
  }

  /** Connect newly-seen streams; prune streams whose audio has ended. Idempotent — safe every tick. */
  scan(): void {
    // Mirrors first: which page streams they already carry is known once they are connected.
    const present = new Map(collectAudioStreams()
      .sort((a, b) => Number(b.mirror) - Number(a.mirror)).map((a) => [a.stream.id, a]));
    const before = this.sources.size;
    for (const [id, audio] of present) {
      if (this.sources.has(id) || this.carriedByMirrors(audio)) continue;
      try {
        const node = this.ctx.createMediaStreamSource(audio.stream);
        node.connect(this.dest);
        this.sources.set(id, { node, ...audio });
        blog(`[record-chunker] mix +stream (${this.sources.size} live)`);
      } catch { /* not connectable yet — retried next tick */ }
    }
    if (this.sources.size > before && this.onAdded) { try { this.onAdded(); } catch { /* */ } }
    // Prune truly-dead streams (all tracks ended) so a long meeting's track churn doesn't accumulate
    // source nodes. A still-live stream is KEPT even if its element left the DOM (the node holds the
    // stream ref and still pulls audio) — presence is not the liveness signal, the track state is.
    // A page stream connected before its track's mirror appeared goes too: the mirror has taken over.
    const had = this.sources.size;
    for (const [id, entry] of this.sources) {
      if (liveTracks(entry.stream).length > 0 && !this.carriedByMirrors(entry)) continue;
      try { entry.node.disconnect(); } catch { /* */ }
      this.sources.delete(id);
      blog(`[record-chunker] mix -stream (${this.sources.size} live)`);
    }
    // Just went silent (all tracks ended → the meeting is closing) — flush the recorder's buffered tail
    // NOW, before the platform navigates the page away and destroys the recorder mid-partial-timeslice.
    if (had > 0 && this.sources.size === 0 && this.onEmpty) { try { this.onEmpty(); } catch { /* */ } }
  }

  start(): void {
    this.scan();
    if (this.timer) return;
    this.timer = setInterval(() => { try { this.scan(); } catch { /* the rescan must never die */ } }, this.intervalMs);
  }

  stop(): void {
    this.stopped = true;
    if (this.timer) { clearInterval(this.timer); this.timer = null; }
    for (const { node } of this.sources.values()) { try { node.disconnect(); } catch { /* */ } }
    this.sources.clear();
    try { this.ctx.close()?.catch?.(() => { /* already closed */ }); } catch { /* */ }
  }
}

/** Options for createRecordingTap — combine all audio elements then optionally override. */
export interface CreateRecordingTapOptions extends RecordingTapOptions {
  /** Provide a ready stream to record (e.g. the mixed-lane tab stream); else all audio elements are combined. */
  stream?: MediaStream;
  /** Page-audio rescan interval in ms (default 2000). The initial first-stream wait is 5 scans. */
  scanIntervalMs?: number;
}

/** Longest wait between two attempts to restart a failed recorder. */
const MAX_RESTART_WAIT_MS = 15_000;

/**
 * The browser recording tap, used by BOTH lanes (gmeet, teams) and both hosts
 * (bot, extension): find every audio element → combine → `MediaRecorderChunker`
 * → recording.v1 chunks via `onChunk`. Recording is platform-agnostic — it
 * records the whole meeting mix — so this is ONE generic tap, not per-lane.
 * (Zoom records via node PulseAudio in @vexa/recording, no browser tap.)
 *
 * Pass `opts.stream` to record a ready stream directly (skips the element
 * combine); otherwise it finds + combines the page's audio elements.
 *
 * The page mix is supervised. When its AudioContext reports an error or stops
 * rendering, the page's audio playback fails, or the MediaRecorder errors, stops
 * or goes quiet, the tap restores playback, replaces both and goes on in a new
 * part (`RecordingChunk.part`), retrying until stop().
 * A final chunk sent while nothing was being recorded says so (`stopped`).
 */
export function createRecordingTap(opts: CreateRecordingTapOptions): RecordingTap {
  const timesliceMs = opts.timesliceMs ?? 15000;
  const intervalMs = opts.scanIntervalMs ?? 2000;
  let chunker: MediaRecorderChunker | null = null;
  let mixer: DynamicAudioMixer | null = null;
  let stopped = false;
  let starting: Promise<void> | null = null;

  // ── supervision of the page mix ──
  let watch: ReturnType<typeof setInterval> | null = null;
  let restarting: Promise<void> | null = null;
  let wake: (() => void) | null = null;          // cuts a restart's wait short on stop()
  let attempts = 0;                              // restarts since a chunk last arrived
  let nextSeq = 0;
  let announced = false;
  let outage: { atMs: number; reason: string } | null = null;   // set while nothing is being recorded

  const newMixer = (deviceless: boolean): DynamicAudioMixer => {
    const m: DynamicAudioMixer = new DynamicAudioMixer(() => chunker?.flush(), intervalMs, {
      deviceless,
      onError: () => {
        if (mixer !== m || stopped) return;
        if (starting) fail("audio_context_error", Date.now());
        else setTimeout(() => { if (mixer === m && !stopped && !starting) replaceIdleMixer(m); }, intervalMs);
      },
    });
    return m;
  };

  /** The context failed while still waiting for the first audio: nothing is lost, watch with a new one. */
  const replaceIdleMixer = (old: DynamicAudioMixer): void => {
    blog("[record-chunker] audio context failed before the first audio — replaced");
    mixer = newMixer(true);
    mixer.onAdded = old.onAdded;
    old.onAdded = null;
    old.stop();
    if (mixer.onAdded) mixer.start();
  };

  const newChunker = (stream: MediaStream, supervised: boolean, part?: RecordingPart): MediaRecorderChunker => {
    const c: MediaRecorderChunker = new MediaRecorderChunker({
      stream,
      timesliceMs,
      onChunk: opts.onChunk,
      onStarted: () => { if (!announced) { announced = true; opts.onStarted?.(); } },
      firstSeq: part?.firstSeq,
      part,
      onFailure: supervised ? (reason) => { if (chunker === c) fail(reason, Date.now()); } : undefined,
      finalStopped: supervised ? () => {
        if (outage && !c.producedData) return outage;
        return Date.now() - c.lastDataAt > 2 * timesliceMs ? { atMs: c.lastDataAt, reason: "recorder_stalled" } : undefined;
      } : undefined,
    });
    return c;
  };

  const startChunker = (stream: MediaStream, supervised: boolean): Promise<void> => {
    if (starting || stopped) return starting ?? Promise.resolve();
    chunker = newChunker(stream, supervised);
    starting = chunker.start();
    if (supervised) startWatch();
    return starting;
  };

  /** The recorder stopped delivering at `atMs`. Replace it, unless that is already under way. */
  const fail = (reason: string, atMs: number): void => {
    if (stopped || restarting) return;
    blog(`[record-chunker] recording interrupted (${reason}) — restarting the recorder`);
    restarting = restart({ atMs, reason })
      .catch((err: any) => { blog(`[record-chunker] restart failed: ${err?.message || err}`); })
      .finally(() => { restarting = null; });
  };

  const restart = async (failure: { atMs: number; reason: string }): Promise<void> => {
    const old = chunker;
    if (old) {
      if (old.producedData) attempts = 0;
      await old.retire();
      nextSeq = old.nextSeq;
      // A recorder that never delivered extends the outage before it; one that did starts a new one.
      if (old.producedData) outage = failure;
      else outage = outage ?? { atMs: old.lastDataAt, reason: failure.reason };
      chunker = null;
    }
    outage = outage ?? failure;
    mixer?.stop();
    mixer = null;
    while (!stopped) {
      const waitMs = attempts === 0 ? 0 : Math.min(intervalMs * 2 ** (attempts - 1), MAX_RESTART_WAIT_MS);
      if (waitMs > 0) {
        await new Promise<void>((resolve) => { wake = resolve; setTimeout(resolve, waitMs); });
        wake = null;
        if (stopped) return;
      }
      // The output device is what usually failed, so try first without one, then with it.
      const deviceless = attempts % 2 === 0;
      attempts++;
      let m: DynamicAudioMixer | null = null;
      try {
        // One device failure reaches the contexts and the elements within the same moment, in any order.
        if (attempts === 1) await new Promise((r) => setTimeout(r, 200));
        if (!(await revivePlayback())) throw new Error("the page's audio playback is still failing");
        if (stopped) return;
        m = newMixer(deviceless);
        mixer = m;
        m.start();
        const part: RecordingPart = { firstSeq: nextSeq, startedAtMs: Date.now(), stoppedAtMs: outage!.atMs, reason: outage!.reason };
        const c = newChunker(m.stream, true, part);
        await c.start();
        if (c.getMediaRecorder()?.state === "recording") {
          chunker = c;
          blog(`[record-chunker] recorder restarted (attempt ${attempts}, chunks continue at ${nextSeq})`);
          return;
        }
      } catch (err: any) {
        blog(`[record-chunker] restart attempt ${attempts} failed: ${err?.message || err}`);
      }
      m?.stop();
      mixer = null;
    }
  };

  const startWatch = (): void => {
    if (watch) return;
    const contextLimitMs = Math.max(5000, 2 * intervalMs);
    const chunkLimitMs = Math.max(3 * timesliceMs, 2 * intervalMs);
    let tickAt = Date.now();
    watch = setInterval(() => {
      const now = Date.now();
      const late = now - tickAt > 3 * intervalMs;
      tickAt = now;
      const m = mixer, c = chunker;
      if (stopped || restarting || !m || !c) return;
      const rendering = m.isRendering();
      // The page itself was frozen: nothing can be read from clocks that did not run.
      if (late) { m.aliveAt = now; c.lastDataAt = now; return; }
      if (c.producedData) { attempts = 0; outage = null; }   // recording again
      if (playbackFailed()) fail("audio_playback_error", now);
      else if (!rendering && now - m.aliveAt > contextLimitMs) fail("audio_context_stalled", m.aliveAt);
      else if (now - c.lastDataAt > chunkLimitMs) fail("recorder_stalled", c.lastDataAt);
    }, intervalMs);
  };

  return {
    async start(): Promise<void> {
      stopped = false;
      if (opts.stream) { await startChunker(opts.stream, false); return; }
      // No ready stream ⇒ build a LIVE mix of the page's audio. Wait (bounded) for the first stream —
      // post-admission the participant / injected <audio> elements appear a beat late — so the
      // MediaRecorder's onStarted t=0 aligns with real audio; the rescan then follows the churn.
      // onEmpty → flush the recorder's buffered tail the instant the mix goes silent (meeting close),
      // so the final partial timeslice (the last few seconds of speech) is a real chunk before the
      // page navigates away on eviction.
      mixer = newMixer(false);
      for (let i = 0; i < 5; i++) {
        mixer.scan();
        if (mixer.connectedCount > 0) break;
        await new Promise((r) => setTimeout(r, intervalMs));
        if (stopped) return;
      }
      if (mixer.connectedCount > 0) {
        mixer.start();
        await startChunker(mixer.stream, true);
        return;
      }
      // Still no audio after the initial wait. NEVER give up: Zoom mirrors a participant's track into
      // the page only when their audio first reaches the bot, which can be long after admission
      // (21 s on one live meeting; the old give-up here lost the whole 28-minute recording). Keep
      // the rescan running and start the recorder on the first stream, without blocking start().
      blog("[record-chunker] no audio streams yet — recording starts with the first one");
      mixer.onAdded = () => {
        if (stopped || !mixer) return;
        mixer.onAdded = null;
        blog("[record-chunker] first audio stream — recording started");
        void startChunker(mixer.stream, true).catch(() => { /* chunker logs its own refusal */ });
      };
      mixer.start();
    },
    async stop(): Promise<void> {
      stopped = true;
      if (watch) { clearInterval(watch); watch = null; }
      wake?.();
      if (starting) await starting.catch(() => { /* */ });
      if (restarting) await restarting;
      const c = chunker;
      const seq = c?.nextSeq ?? nextSeq;
      if (c && c.getMediaRecorder()?.state === "recording") {
        await c.stop();
      } else if (starting && !opts.stream && seq > 0) {
        // Nothing was being recorded when the meeting ended: close the recording and say so.
        const at = outage ?? { atMs: c?.lastDataAt ?? Date.now(), reason: "recorder_stopped" };
        try { await opts.onChunk({ base64: "", chunkSeq: seq, isFinal: true, mimeType: "audio/webm", stopped: at }); }
        catch (err: any) { blog(`[record-chunker] final chunk callback failed: ${err?.message || err}`); }
      }
      chunker = null;
      starting = null;
      mixer?.stop();
      mixer = null;
    },
  };
}
