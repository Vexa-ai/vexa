/**
 * Say which audio codec arrived and whether the browser is decoding it, so a join that hears
 * nothing names its cause in the log instead of looking like a quiet meeting.
 *
 * Observation only: it decides nothing about capture.
 */
import { observedPeerConnections, type ObservedPeerConnection } from '../remote-audio-hook.js';
import { teamsCodecGuardStats, type TeamsCodecGuardStats } from './codec-guard.js';

/**
 * What a reading supports:
 *  - `decoding`: at least one inbound audio stream is producing samples;
 *  - `proprietary-codec`: packets arrive on `audio/L16` and nothing decodes them;
 *  - `no-samples`: packets arrive on another codec and nothing decodes them;
 *  - `no-inbound-audio`: no inbound audio stream with packets yet.
 */
export type InboundAudioVerdict = 'decoding' | 'proprietary-codec' | 'no-samples' | 'no-inbound-audio';

/** The typed observation emitted each time the codec picture changes. */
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
  /** Default `readInboundAudioCodecs()`. */
  read?: () => Promise<InboundAudioCodec[]>;
  /** Default: this page's guard counters. */
  guard?: () => TeamsCodecGuardStats;
  /** First readings after start, in ms. Default [20 s, 60 s]. */
  delaysMs?: number[];
  /** Then one reading per this many ms. Default 120 s. 0 turns the repeat off. */
  everyMs?: number;
  now?: () => number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (h: unknown) => void;
}

/** Read the codec a few times through the meeting and report once per change of (verdict, codecs). `probe()` reads now. */
export function startInboundCodecWatch(
  opts: InboundCodecWatchOptions = {},
): { stop: () => void; probe: () => Promise<InboundCodecObservation | null> } {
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

/** The codec and counters of one inbound audio RTP stream, from `getStats()`. */
export interface InboundAudioCodec {
  mimeType?: string;
  payloadType?: number;
  clockRate?: number;
  packetsReceived?: number;
  totalSamplesReceived?: number;
}

/** Read the inbound audio codecs of `pcs` (default: the hook's registry). Never throws; a closed connection adds nothing. */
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
    } catch { /* closed */ }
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

/** One line per stream for the log: `audio/opus pt=111 packets=1200 samples=960000`. */
export function describeInboundAudio(codecs: InboundAudioCodec[]): string {
  if (!codecs.length) return 'none';
  return codecs.map((c) => `${c.mimeType ?? '?'} pt=${c.payloadType ?? '?'} packets=${c.packetsReceived ?? '?'} samples=${c.totalSamplesReceived ?? '?'}`).join('; ');
}
