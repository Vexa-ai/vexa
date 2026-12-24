/**
 * A meeting heard through Jitsi's videobridge: join is waiting for the bridge to connect, capture is reading what it
 * sent. Pure: the stream and the decoders are ports.
 *
 * Time. A packet's clock counts from the opening of its connection, the same for every stream of it, so one arrival
 * time places them all. A stream whose clock runs far from the arrivals is placed by its own.
 */
import type { AudioStreamReader, StreamEntry } from '../../recording/voice-note.js';
import type { BackendCapture, MeetingBackend, SourceSound } from '../port.js';
import { bridgeEntry, type BridgeEntry } from './entries.js';
import type { OpusDecoders } from './opus.js';

export interface JitsiBridgeOptions {
  name: string;
  reader: AudioStreamReader;
  decoders: OpusDecoders;
  close(): Promise<void>;
  /** How long to wait for the bridge's first connection. */
  waitMs: number;
  /** With nothing at all for this long the bridge is gone. It tries again every 30 s at the latest. */
  quietMs?: number;
  /** After the bridge says it is over, another bridge of the server may take the conference on for this long. */
  handoverMs?: number;
  blockMs?: number;
  drainMs?: number;
  now?: () => number;
  log?: (m: string) => void;
}

/** Times below this are the network's, not a loss worth telling. */
const GAP_MS = 1_000;
/** Somebody heard this shortly before the connection broke was speaking. */
const SPEAKING_MS = 2_000;
const EARLY_MS = 2_000, LATE_MS = 30_000;
const CLOCK_PER_MS = 48;
const LANE_PER_MS = 16;
const RETRY_MS = 500;

interface Stream {
  channel: number;
  who?: string;
  /** The person's key, fixed when the channel is first told of. */
  key?: string;
  opus: boolean;
  order?: number;
  /** Where this stream's clock began, when it does not follow its connection's. */
  began?: number;
  endMs?: number;
}

const arrivedMs = (e: StreamEntry): number => Number(e.id.split('-')[0]);
const pause = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export function createJitsiBridge(opts: JitsiBridgeOptions): MeetingBackend & { sound: SourceSound } {
  const now = opts.now ?? Date.now;
  const log = opts.log ?? ((m: string) => console.error(m));
  const blockMs = opts.blockMs ?? 1_000, quietMs = opts.quietMs ?? 90_000, drainMs = opts.drainMs ?? 5_000;
  const handoverMs = opts.handoverMs ?? 10_000;
  let left = false, capturing = false, closed = false;

  const close = async (): Promise<void> => {
    if (closed) return;
    closed = true;
    opts.decoders.free();
    try { await opts.close(); } catch { /* the connection is gone already */ }
  };
  const leave = async (): Promise<void> => {
    left = true;
    if (!capturing) await close();
  };

  /** The next entries, or undefined when the stream could not be read. */
  let unreadable = false;
  const read = async (after: string, waitMs: number): Promise<StreamEntry[] | undefined> => {
    try {
      const entries = await opts.reader.read(after, waitMs);
      unreadable = false;
      return entries;
    } catch {
      if (!unreadable && !left) log(`[bot] ${opts.name}: the stream cannot be read; trying again`);
      unreadable = true;
      await pause(Math.min(RETRY_MS, waitMs));
      return undefined;
    }
  };

  return {
    name: opts.name,
    sound: 'per_person',
    channelKey: (channel) => `${opts.name}-${channel}`,
    join: {
      async join(report) {
        await report('awaiting_admission');
        const deadline = now() + opts.waitMs;
        for (let after = '0-0'; !left && now() < deadline;) {
          for (const e of await read(after, Math.max(1, Math.min(blockMs, deadline - now()))) ?? []) {
            after = e.id;
            if (bridgeEntry(e.frame)?.is === 'open') return 'admitted';
          }
        }
        await close();
        return { outcome: 'timeout', reason: `${opts.name}: the_bridge_did_not_connect` };
      },
      onRemoval: () => () => { /* the bridge says only that it is over */ },
      leave,
      withdraw: leave,
    },
    async startCapture(capture) {
      capturing = true;
      let stopping = false, drainUntil = 0;
      const hear = createListener(capture, opts.decoders, log, opts.name);
      const loop = (async () => {
        let after = '0-0', heardAt = now(), overAt = Infinity, newest: string | undefined;
        for (;;) {
          if (stopping && now() >= drainUntil) return;
          const entries = await read(after, stopping ? 50 : Math.max(1, Math.min(blockMs, overAt - now())));
          if (stopping && !entries?.length) return;
          for (const e of entries ?? []) {
            after = e.id;
            heardAt = now();
            const entry = bridgeEntry(e.frame);
            if (entry?.is === 'open') { newest = entry.connection; overAt = Infinity; }
            // A bridge the conference has left may say that it is over long after the next one took it on.
            else if (entry?.is === 'over' && entry.connection === newest) overAt = heardAt + handoverMs;
            if (entry) await hear(entry, arrivedMs(e));
          }
          if (!stopping && (now() >= overAt || now() - heardAt > quietMs)) return capture.ended('meeting_ended');
        }
      })().catch(() => capture.fault('reading_failed'));
      return async () => {
        stopping = true;
        drainUntil = now() + drainMs;
        await loop;
        await close();
      };
    },
  };
}

/** Turns entries into the sound, names and gaps of the people in the room. */
function createListener(capture: BackendCapture, decoders: OpusDecoders, log: (m: string) => void, name: string) {
  const streams = new Map<string, Stream>();
  const names = new Map<string, string>();
  let connection: string | undefined;
  let began: number | undefined;                        // the connection's clock, as epoch ms
  let lastSoundMs = 0;
  let toldNotOpus = false, toldUnreadable = false;

  const tell = (tag: string, s: Stream): void => {
    const shown = s.who === undefined ? undefined : names.get(s.who);
    s.key ??= s.who ?? tag;
    capture.person({ channel: s.channel, key: s.key, ...(shown ? { name: shown } : {}) });
  };
  const streamOf = (tag: string): Stream => {
    let s = streams.get(tag);
    if (!s) streams.set(tag, s = { channel: streams.size, opus: true });
    return s;
  };

  const opened = (id: string, at: number): void => {
    if (connection !== undefined) {
      for (const { channel, endMs } of streams.values()) {
        const wasSpeaking = endMs !== undefined && endMs >= lastSoundMs - SPEAKING_MS;
        if (wasSpeaking && at - endMs >= GAP_MS) capture.gap({ channel, fromMs: endMs, toMs: at, reason: 'connection_lost' });
      }
    }
    connection = id;
    began = undefined;
    for (const [tag, s] of streams) { s.order = s.began = s.endMs = undefined; decoders.forget(tag); }
  };

  const started = (e: Extract<BridgeEntry, { is: 'start' }>): void => {
    const s = streamOf(e.tag);
    s.who = e.who;
    s.opus = e.opus;
    s.order = s.began = undefined;
    decoders.forget(e.tag);
    tell(e.tag, s);
    if (!e.opus && !toldNotOpus) { toldNotOpus = true; capture.fault('sound_is_not_opus'); }
  };

  const packet = async (e: Extract<BridgeEntry, { is: 'packet' }>, at: number): Promise<void> => {
    const known = streams.has(e.tag);
    const s = streamOf(e.tag);
    if (!known) tell(e.tag, s);
    if (!s.opus || (s.order !== undefined && e.order <= s.order)) return;      // late: its place is already past
    const skipped = s.order !== undefined && e.order > s.order + 1;
    s.order = e.order;

    began ??= at - e.clock / CLOCK_PER_MS;
    let tsMs = (s.began ?? began) + e.clock / CLOCK_PER_MS;
    if (tsMs - at > EARLY_MS || at - tsMs > LATE_MS) {
      s.began = at - e.clock / CLOCK_PER_MS;
      tsMs = at;
    }
    if (skipped && s.endMs !== undefined && tsMs - s.endMs >= GAP_MS) {
      capture.gap({ channel: s.channel, fromMs: s.endMs, toMs: tsMs, reason: 'platform_dropped' });
    }
    const pcm = await decoders.decode(e.tag, e.opus);
    if (!pcm) {
      if (!toldUnreadable) { toldUnreadable = true; log(`[bot] ${name}: a packet could not be decoded and was skipped`); }
      return;
    }
    s.endMs = tsMs + pcm.length / LANE_PER_MS;
    lastSoundMs = Math.max(lastSoundMs, s.endMs);
    capture.audio(s.channel, undefined, pcm, tsMs);
  };

  return async (e: BridgeEntry, at: number): Promise<void> => {
    if (e.is === 'person') {
      names.set(e.who, e.name);
      for (const [tag, s] of streams) if (s.who === e.who) tell(tag, s);
    } else if (e.is === 'open') opened(e.connection, at);
    else if (e.connection !== connection || e.is === 'over') return;
    else if (e.is === 'start') started(e);
    else await packet(e, at);
  };
}
