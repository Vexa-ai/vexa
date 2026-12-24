/**
 * One audio stream that follows the meeting: every audio stream now playing on the page is connected to it,
 * and streams that have ended are removed.
 *
 * Why not combine once: platforms deliver each participant as a track of their own and replace tracks all
 * the time. A mix made once goes silent when its first tracks end.
 */
import { pageLog } from "./page-log.js";

/** One element's audio. `mirror`: the element was injected by the remote-audio hook and its stream
 *  holds a single remote track, which the page may also play from a stream of its own. */
interface PageAudio { stream: MediaStream; mirror: boolean }

const liveTracks = (s: MediaStream): MediaStreamTrack[] => s.getAudioTracks().filter((t) => t.readyState === "live");

/**
 * Every stream on the page with a live audio track, from `audio` and `video` elements. An element without
 * `srcObject` is captured once and the capture is remembered on it: capturing again would give a new stream
 * id each scan and connect the same audio twice.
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
      // An element may linger with an ended track; connecting it would only have it removed again.
      if (s && liveTracks(s).length > 0) out.push({ stream: s, mirror: el.dataset?.vexaInjected === "true" });
    } catch { /* not probeable; skip */ }
  }
  return out;
}

/** A context at the device's full sample rate: this mix is to be listened to. `deviceless` asks for one that
 *  renders on a timer instead of an output device, so it works while the device does not; ignored where
 *  unsupported. */
function newAudioContext(deviceless: boolean): AudioContext {
  if (deviceless) {
    try { return new AudioContext({ sinkId: { type: "none" } } as AudioContextOptions); }
    catch { /* unsupported: use the default device */ }
  }
  return new AudioContext();
}

export class DynamicAudioMixer {
  private readonly ctx: AudioContext;
  private readonly dest: MediaStreamAudioDestinationNode;
  private readonly sources = new Map<string, PageAudio & { node: MediaStreamAudioSourceNode }>();
  private timer: ReturnType<typeof setInterval> | null = null;
  /** Called when a scan connected a new stream. */
  onAdded: (() => void) | null = null;
  private stopped = false;
  private lastTime = -1;
  /** Epoch ms at which the context was last seen rendering. */
  aliveAt = Date.now();

  /**
   * `onEmpty` is called when the last live stream ends: the meeting is closing. `onError` is called when the
   * audio device or the renderer fails: the mix is silent from then on.
   */
  constructor(private readonly opts: { onEmpty: () => void; onError: () => void; intervalMs: number; deviceless: boolean }) {
    this.ctx = newAudioContext(opts.deviceless);
    this.ctx.resume?.()?.catch?.(() => { /* checked by isRendering() */ });
    this.ctx.addEventListener?.("error", () => { if (!this.stopped) opts.onError(); });
    this.dest = this.ctx.createMediaStreamDestination();
  }

  /** The mix. The same object for the mixer's whole life, whatever is connected underneath. */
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

  /** Connect streams not seen before and remove those that ended. Safe to call any time. */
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
        pageLog(`mix +stream (${this.sources.size} live)`);
      } catch { /* not connectable yet — retried next tick */ }
    }
    if (this.sources.size > before) this.onAdded?.();
    // A live stream stays even when its element has left the page: its audio still comes in. A page stream
    // connected before its track's mirror appeared goes: the mirror has taken over.
    const had = this.sources.size;
    for (const [id, entry] of this.sources) {
      if (liveTracks(entry.stream).length > 0 && !this.carriedByMirrors(entry)) continue;
      try { entry.node.disconnect(); } catch { /* */ }
      this.sources.delete(id);
      pageLog(`mix -stream (${this.sources.size} live)`);
    }
    if (had > 0 && this.sources.size === 0) this.opts.onEmpty();
  }

  /** Scan now, then on every interval. */
  start(): void {
    this.scan();
    if (this.timer) return;
    this.timer = setInterval(() => { try { this.scan(); } catch { /* the next scan tries again */ } }, this.opts.intervalMs);
  }

  /** Stop scanning, disconnect everything, close the audio context. */
  stop(): void {
    this.stopped = true;
    if (this.timer) { clearInterval(this.timer); this.timer = null; }
    for (const { node } of this.sources.values()) { try { node.disconnect(); } catch { /* */ } }
    this.sources.clear();
    try { this.ctx.close()?.catch?.(() => { /* already closed */ }); } catch { /* */ }
  }
}
