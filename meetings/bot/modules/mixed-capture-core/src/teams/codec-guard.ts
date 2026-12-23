/**
 * Teams codec guard — keep a Teams call on a codec the browser itself decodes.
 *
 * Teams' calling config (`GET https://…/config/v<N>/…`, JSON) can switch a call to Microsoft's own
 * audio codecs (SATIN, MUCHv2, MUCHv3) through an `audioWasmCodec` block, e.g.
 * `SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec = { enable: true, codec: "SatinFB" }`
 * (other call types carry it under sibling keys such as `useInsertableStreamsMultiparty`). The SDP
 * then offers `audio/L16` and Teams decodes the RTP payload itself, in WebAssembly, through
 * insertable streams, playing the result through a stream of its own. The native remote track — the
 * one `installRemoteAudioHook` mirrors into the mixed lane — receives packets but decodes nothing:
 * `inbound-rtp.totalSamplesReceived` stays 0 and the bot records silence while speaker hints keep
 * arriving.
 *
 * Two pieces, both page code:
 *   • `installTeamsCodecGuard` wraps `window.fetch` so every 200 response from a `/config/v<N>/`
 *     path has each enabled `audioWasmCodec` switched off before Teams reads it; the call then
 *     negotiates Opus, which the browser decodes natively. Every other request passes through
 *     untouched, and any failure while rewriting hands Teams the original response.
 *   • `startInboundCodecWatch` reads `getStats()` on the peer connections the remote-audio hook
 *     registered and reports the negotiated inbound audio codec, so a deaf join names its cause in
 *     the bot log instead of looking like a quiet meeting.
 *
 * The mechanism was reported in Vexa-ai/vexa#2084 (finding credited there to
 * attendee-labs/attendee#1208).
 *
 * Consumed by:
 *  - the bot: bundled into browser-utils.global.js; the capture bridge installs the guard at
 *    document start on Teams, before the remote-audio hook, and starts the watch in the Teams lane.
 */
import { observedPeerConnections, type ObservedPeerConnection } from '../remote-audio-hook.js';

/** Paths of Teams' calling config: `/config/v1/…`, `/config/v2/…`. */
const CONFIG_PATH = /^\/config\/v\d+\//i;
/** The config is a few kB of nesting; a bound keeps a cyclic or pathological body harmless. */
const MAX_DEPTH = 40;

/** One codec block the guard switched off: where it sat in the config, and which codec it named. */
export interface DisabledWasmCodec {
  /** Dotted path of the `audioWasmCodec` block, e.g. `SkypeWebMedia.mediaAgent.useInsertableStreams.audioWasmCodec`. */
  path: string;
  /** The block's `codec` value where present (`SatinFB`, `MUCHv2`, …). */
  codec?: string;
}

/** Whether `input` (a string, URL or Request, as `fetch` accepts) addresses Teams' calling config. */
export function isTeamsCallingConfigUrl(input: unknown, base?: string): boolean {
  try {
    const raw = typeof Request !== 'undefined' && input instanceof Request ? input.url : String(input);
    const origin = base ?? (typeof location !== 'undefined' ? location.href : undefined);
    return CONFIG_PATH.test(new URL(raw, origin).pathname);
  } catch {
    return false;
  }
}

const enabled = (v: unknown): boolean =>
  v === true || v === 1 || (typeof v === 'string' && v.trim().toLowerCase() === 'true');

/**
 * Switch off, in place, every enabled `audioWasmCodec` block anywhere in `config`. Returns the
 * blocks it switched off (empty when the config asks for no proprietary codec).
 */
export function disableAudioWasmCodecs(config: unknown): DisabledWasmCodec[] {
  const out: DisabledWasmCodec[] = [];
  const walk = (node: unknown, path: string, depth: number): void => {
    if (!node || typeof node !== 'object' || depth > MAX_DEPTH) return;
    for (const key of Object.keys(node as object)) {
      const child = (node as Record<string, unknown>)[key];
      if (!child || typeof child !== 'object') continue;
      const here = path ? `${path}.${key}` : key;
      const block = child as Record<string, unknown>;
      if (key === 'audioWasmCodec' && enabled(block.enable)) {
        block.enable = false;
        out.push(typeof block.codec === 'string' ? { path: here, codec: block.codec } : { path: here });
      } else {
        walk(child, here, depth + 1);
      }
    }
  };
  walk(config, '', 0);
  return out;
}

/**
 * The config response Teams should read: the original when there is nothing to change or
 * anything goes wrong, otherwise a copy (same status, headers and url) with every
 * `audioWasmCodec` switched off.
 */
export async function rewriteTeamsConfigResponse(
  res: Response,
): Promise<{ response: Response; disabled: DisabledWasmCodec[] }> {
  try {
    if (!res || res.status !== 200) return { response: res, disabled: [] };
    const config = JSON.parse(await res.clone().text());
    const disabled = disableAudioWasmCodecs(config);
    if (!disabled.length) return { response: res, disabled };
    const headers = new Headers(res.headers);
    // The body below is plain, re-serialized JSON: the original's encoding and length no longer describe it.
    headers.delete('content-encoding');
    headers.delete('content-length');
    const response = new Response(JSON.stringify(config), { status: res.status, statusText: res.statusText, headers });
    Object.defineProperty(response, 'url', { value: res.url });
    Object.defineProperty(response, 'redirected', { value: res.redirected });
    return { response, disabled };
  } catch {
    return { response: res, disabled: [] };
  }
}

/** What the guard has seen on this page — read by the codec watch to say whether a config passed. */
export interface TeamsCodecGuardStats {
  /** Calling-config responses that reached the guard. */
  configsSeen: number;
  /** Of those, the ones it rewrote. */
  configsRewritten: number;
  /** Every block it switched off, in order. */
  disabled: DisabledWasmCodec[];
}

export interface TeamsCodecGuardOptions {
  log?: (msg: string) => void;
  /** The window whose `fetch` to wrap (injectable for tests). Defaults to the global window. */
  target?: { fetch?: typeof fetch } & Record<string, any>;
}

/** The guard's counters on `target` (zeros where it never installed). */
export function teamsCodecGuardStats(target: Record<string, any> = globalThis as any): TeamsCodecGuardStats {
  return target.__vexaTeamsCodecGuardStats ?? { configsSeen: 0, configsRewritten: 0, disabled: [] };
}

/**
 * Wrap `fetch` so Teams' calling config never enables a proprietary audio codec (idempotent).
 * MUST run before Teams' own scripts fetch the config — install it at document start. Returns true
 * when installed now; false when already installed or the page has no fetch.
 */
export function installTeamsCodecGuard(opts: TeamsCodecGuardOptions = {}): boolean {
  const win = opts.target ?? (globalThis as any);
  const log = (m: string): void => { try { (opts.log || win.logBot || (() => {}))(m); } catch { /* ignore */ } };
  if (win.__vexaTeamsCodecGuard || typeof win.fetch !== 'function') return false;
  win.__vexaTeamsCodecGuard = true;
  const stats: TeamsCodecGuardStats = { configsSeen: 0, configsRewritten: 0, disabled: [] };
  win.__vexaTeamsCodecGuardStats = stats;

  const original: typeof fetch = win.fetch;
  const guarded = function fetch(this: unknown, input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
    const pending = original.apply(this, arguments as unknown as [RequestInfo | URL, RequestInit?]);
    if (!isTeamsCallingConfigUrl(input) || !pending || typeof (pending as any).then !== 'function') return pending;
    return pending.then(async (res) => {
      const { response, disabled } = await rewriteTeamsConfigResponse(res);
      stats.configsSeen++;
      if (disabled.length) {
        stats.configsRewritten++;
        stats.disabled.push(...disabled);
        let where = '';
        try { where = new URL(res.url).pathname; } catch { /* keep it short */ }
        log(`[TeamsCodec] calling config ${where}: disabled ${disabled
          .map((d) => `${d.path}${d.codec ? ` (${d.codec})` : ''}`).join(', ')} — the call stays on Opus`);
      }
      return response;
    });
  };
  win.fetch = guarded;
  log('[TeamsCodec] guard installed — calling configs will not enable a proprietary audio codec');
  return true;
}

/** The negotiated codec and counters of one inbound audio RTP stream (`getStats()`). */
export interface InboundAudioCodec {
  mimeType?: string;
  payloadType?: number;
  clockRate?: number;
  packetsReceived?: number;
  totalSamplesReceived?: number;
}

/**
 * The verdict a reading supports:
 *  - `decoding` — at least one inbound audio stream is producing samples;
 *  - `proprietary-codec` — packets arrive on `audio/L16` and nothing decodes them (the deaf join);
 *  - `no-samples` — packets arrive on some other codec and nothing decodes them;
 *  - `no-inbound-audio` — no inbound audio stream with packets yet.
 */
export type InboundAudioVerdict = 'decoding' | 'proprietary-codec' | 'no-samples' | 'no-inbound-audio';

/** Read the inbound audio codecs of `pcs` (default: the remote-audio hook's registry). Never throws. */
export async function readInboundAudioCodecs(
  pcs: ObservedPeerConnection[] = observedPeerConnections(),
): Promise<InboundAudioCodec[]> {
  const out: InboundAudioCodec[] = [];
  for (const pc of pcs) {
    const getStats = (pc as { getStats?: () => Promise<Iterable<[string, any]> | { forEach: Function }> }).getStats;
    if (typeof getStats !== 'function') continue;
    try {
      const report: any = await getStats.call(pc);
      const byId = new Map<string, any>();
      report.forEach((s: any) => { if (s && s.id) byId.set(s.id, s); });
      for (const s of byId.values()) {
        if (s.type !== 'inbound-rtp' || (s.kind ?? s.mediaType) !== 'audio') continue;
        const codec = s.codecId ? byId.get(s.codecId) : undefined;
        out.push({
          mimeType: codec?.mimeType,
          payloadType: codec?.payloadType,
          clockRate: codec?.clockRate,
          packetsReceived: s.packetsReceived,
          totalSamplesReceived: s.totalSamplesReceived,
        });
      }
    } catch { /* a closed connection has nothing to say */ }
  }
  return out;
}

/** What `codecs` says about whether the browser is decoding the meeting's audio. */
export function inboundAudioVerdict(codecs: InboundAudioCodec[]): InboundAudioVerdict {
  const live = codecs.filter((c) => (c.packetsReceived ?? 0) > 0);
  if (!live.length) return 'no-inbound-audio';
  if (live.some((c) => (c.totalSamplesReceived ?? 0) > 0)) return 'decoding';
  return live.some((c) => (c.mimeType ?? '').toLowerCase() === 'audio/l16') ? 'proprietary-codec' : 'no-samples';
}

/** One log-friendly line per stream: `audio/opus pt=111 packets=1200 samples=960000`. */
export function describeInboundAudio(codecs: InboundAudioCodec[]): string {
  if (!codecs.length) return 'none';
  return codecs.map((c) => `${c.mimeType ?? '?'} pt=${c.payloadType ?? '?'} packets=${c.packetsReceived ?? '?'} samples=${c.totalSamplesReceived ?? '?'}`).join('; ');
}

/** The typed observation the watch emits each time the codec picture changes. */
export interface InboundCodecObservation {
  kind: 'inbound-audio-codec';
  verdict: InboundAudioVerdict;
  codecs: InboundAudioCodec[];
  guard: TeamsCodecGuardStats;
  tMs: number;
}

export interface InboundCodecWatchOptions {
  log?: (msg: string) => void;
  onObservation?: (o: InboundCodecObservation) => void;
  /** Codec reader (injectable for tests). Defaults to `readInboundAudioCodecs()`. */
  read?: () => Promise<InboundAudioCodec[]>;
  /** Guard counters (injectable for tests). Defaults to this page's guard. */
  guard?: () => TeamsCodecGuardStats;
  /** First readings after start, in ms. Default [20 s, 60 s]. */
  delaysMs?: number[];
  /** Then one reading per this many ms. Default 120 s. 0 disables the repeat. */
  everyMs?: number;
  now?: () => number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (h: unknown) => void;
}

/**
 * Report the inbound audio codec a few times through the meeting, once per change in
 * (verdict, codecs). Observation only: it decides nothing about capture. Returns stop().
 */
export function startInboundCodecWatch(opts: InboundCodecWatchOptions = {}): { stop: () => void; probe: () => Promise<InboundCodecObservation | null> } {
  const log = (m: string): void => { try { (opts.log || (() => {}))(m); } catch { /* ignore */ } };
  const read = opts.read ?? (() => readInboundAudioCodecs());
  const guard = opts.guard ?? (() => teamsCodecGuardStats());
  const now = opts.now ?? (() => Date.now());
  const setTimer = opts.setTimer ?? ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = opts.clearTimer ?? ((h) => clearTimeout(h as any));
  const delays = opts.delaysMs ?? [20_000, 60_000];
  const every = opts.everyMs ?? 120_000;
  const timers: unknown[] = [];
  let stopped = false;
  let last = '';

  const probe = async (): Promise<InboundCodecObservation | null> => {
    try {
      const codecs = await read();
      const verdict = inboundAudioVerdict(codecs);
      const g = guard();
      const key = `${verdict}|${codecs.map((c) => `${c.mimeType}/${c.payloadType}`).sort().join(',')}`;
      if (key === last) return null;
      last = key;
      const o: InboundCodecObservation = { kind: 'inbound-audio-codec', verdict, codecs, guard: g, tMs: now() };
      log(`[TeamsCodec] inbound ${describeInboundAudio(codecs)} — ${verdict}; guard: ${g.configsSeen} config(s) seen, ${g.configsRewritten} rewritten`);
      if (verdict === 'proprietary-codec') {
        log('[TeamsCodec] WARNING inbound audio is audio/L16 with 0 decoded samples — Teams is decoding in its own codec and capture is deaf');
      }
      if (g.configsSeen === 0 && verdict !== 'no-inbound-audio') {
        log('[TeamsCodec] no calling config passed the guard on this page');
      }
      try { opts.onObservation?.(o); } catch { /* never breaks capture */ }
      return o;
    } catch {
      return null;
    }
  };

  let elapsed = 0;
  for (const d of delays) {
    elapsed = d;
    timers.push(setTimer(() => { if (!stopped) void probe(); }, d));
  }
  if (every > 0) {
    const tick = (): void => {
      if (stopped) return;
      void probe();
      timers.push(setTimer(tick, every));
    };
    timers.push(setTimer(tick, elapsed + every));
  }
  return {
    stop: () => { stopped = true; for (const t of timers) clearTimer(t); },
    probe,
  };
}
