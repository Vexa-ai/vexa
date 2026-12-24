/**
 * The entries meeting-api writes for a Jitsi server (`platforms/jitsi_bridge/messages.py`), as JSON in the frame field
 * of the meeting's stream. meeting-api has checked them; what is still not one of these is skipped.
 */
export type BridgeEntry =
  /** The bridge connected. What an older connection still delivers is not heard any more. */
  | { is: 'open'; connection: string }
  /** A stream of sound begins, or begins again. `who` is the participant's id in the room. */
  | { is: 'start'; connection: string; tag: string; who?: string; opus: boolean }
  /** One Opus packet. `order` grows by one a packet; `clock` is its time in 48 kHz samples. */
  | { is: 'packet'; connection: string; tag: string; order: number; clock: number; opus: Uint8Array }
  /** This connection's bridge says that the conference is over. */
  | { is: 'over'; connection: string }
  /** The name somebody shows in the room; empty when they have none. */
  | { is: 'person'; who: string; name: string };

const text = (v: unknown): v is string => typeof v === 'string';

export function bridgeEntry(frame: Uint8Array | undefined): BridgeEntry | undefined {
  if (!frame) return undefined;
  let e: Record<string, unknown> | null;
  try { e = JSON.parse(Buffer.from(frame).toString('utf8')) as Record<string, unknown> | null; } catch { return undefined; }
  if (!e || typeof e !== 'object') return undefined;
  if (text(e.who) && text(e.name)) return { is: 'person', who: e.who, name: e.name };
  if (!text(e.c)) return undefined;
  if (e.open === true) return { is: 'open', connection: e.c };
  if (e.over === true) return { is: 'over', connection: e.c };
  if (text(e.start)) {
    return { is: 'start', connection: e.c, tag: e.start, opus: e.opus === true, ...(text(e.who) ? { who: e.who } : {}) };
  }
  if (text(e.tag) && Number.isSafeInteger(e.n) && Number.isSafeInteger(e.ts) && text(e.opus)) {
    return { is: 'packet', connection: e.c, tag: e.tag, order: e.n as number, clock: e.ts as number,
      opus: new Uint8Array(Buffer.from(e.opus, 'base64')) };
  }
  return undefined;
}
