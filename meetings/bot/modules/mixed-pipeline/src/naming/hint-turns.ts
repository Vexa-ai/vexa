/**
 * The UI's hints as lit intervals per name, shifted back onto the audio clock.
 *
 * A hint marks the start of that name's turn. The turn ends at the same name's next hint, at an
 * explicit end event, or when it has gone unrefreshed for the grace period. Turns of different
 * names may overlap: several people can be lit at once, and one person's hint never closes
 * another's.
 */

/** Where a hint came from. Each kind trails the audio by its own amount. */
export type HintKind = 'dom-active' | 'caption' | 'dom-outline';

/** How far each kind trails the audio it describes, ms. */
const KIND_LAG_MS: Record<HintKind, number> = {
  'dom-active': 250,
  'caption': 1000,
  'dom-outline': 200,
};

/** Read a number from the environment, else the fallback. Zero is a value here. */
export function envNumber(name: string, fallback: number): number {
  const raw = typeof process !== 'undefined' ? process.env?.[name] : undefined;
  const n = raw !== undefined ? Number(raw) : NaN;
  return Number.isFinite(n) ? n : fallback;
}

/** How long an open turn stays valid without a refresh. The capture side re-asserts the active
 *  speaker about every 2 s, so this tolerates one missed beat; a speaker who stopped then decays
 *  and no longer outvotes the next one. */
const OPEN_TURN_GRACE_MS = envNumber('VEXA_OPEN_TURN_GRACE_MS', 4000);
/** A closed turn shorter than this is a flicker (noise lighting a tile) and counts for nothing.
 *  Open turns are exempt. */
const FLICKER_MIN_MS = Number((typeof process !== 'undefined' && process.env?.VEXA_FLICKER_MIN_MS) || 1000);
/** Turns kept per kind. */
const DEFAULT_HINT_LOG_LIMIT = 2000;

export interface HintEvent {
  /** Display name from the platform UI. */
  name: string;
  /** Wall-clock ms when the signal was observed (same timebase as the turns it will name). */
  tMs: number;
  kind: HintKind;
  /** Explicit turn end. Ends the name's open turn instead of starting a new one. */
  isEnd?: boolean;
  /** When the name's speech began, where that is known better than by the lag of its kind. Nobody else is lit from
   *  then on: a source that can say this shows one speaker at a time. */
  sinceMs?: number;
}

/** One stretch during which a name was lit, on the audio clock. */
interface HintTurn {
  name: string;
  tStartMs: number;
  /** Undefined while the turn is open. */
  tEndMs?: number;
}

/** How long each name was lit inside a window. */
export interface LitTime {
  /** Overlap with the window widened by the match tolerance: decides who is a candidate. */
  ms: number;
  /** Overlap with the window itself (plus a small slack): decides who may win. */
  supportMs: number;
  /** Overlap with the window exactly: tells whether the name was lit through all of it. */
  litMs: number;
  /** Start of the name's most recent overlapping turn: breaks near-ties in favour of the newer. */
  lastStart: number;
}

export class HintTurns {
  private readonly lag: Record<HintKind, number>;
  private readonly limit: number;
  /** Turns per kind, oldest first. */
  private readonly turns = new Map<HintKind, HintTurn[]>();

  constructor(opts: { kindLagMs?: Partial<Record<HintKind, number>>; hintLogLimit?: number } = {}) {
    this.lag = { ...KIND_LAG_MS, ...opts.kindLagMs };
    this.limit = opts.hintLogLimit ?? DEFAULT_HINT_LOG_LIMIT;
  }

  /** Record one hint. It closes and reopens its own name's turn, so that the grace period starts again; an
   *  end without a name closes every open turn. */
  record(ev: HintEvent): void {
    if (!ev.name && !ev.isEnd) return;
    let log = this.turns.get(ev.kind);
    if (!log) this.turns.set(ev.kind, log = []);
    const t = ev.tMs - this.lag[ev.kind];
    for (let i = log.length - 1; i >= 0; i--) {
      if (log[i].tEndMs !== undefined || (ev.name && log[i].name !== ev.name)) continue;
      log[i].tEndMs = t;
      if (ev.name) break;
    }
    if (ev.isEnd) return;
    if (ev.sinceMs !== undefined) {
      for (const turn of log) {
        if (turn.tStartMs + OPEN_TURN_GRACE_MS < ev.sinceMs && turn.tEndMs === undefined) continue;
        if ((turn.tEndMs ?? Infinity) > ev.sinceMs) turn.tEndMs = Math.max(turn.tStartMs, ev.sinceMs);
      }
    }
    log.push({ name: ev.name, tStartMs: ev.sinceMs ?? t });
    if (log.length > this.limit) log.splice(0, log.length - this.limit);
  }

  /** Per-name lit time over [tStartMs, tEndMs], flicker-debounced, stale open turns decayed. */
  litOver(tStartMs: number, tEndMs: number, toleranceMs: number, supportSlackMs: number): Map<string, LitTime> {
    const lit = new Map<string, LitTime>();
    for (const log of this.turns.values()) {
      for (const turn of log) {
        if (turn.tEndMs !== undefined && turn.tEndMs - turn.tStartMs < FLICKER_MIN_MS) continue;
        const end = turn.tEndMs ?? turn.tStartMs + OPEN_TURN_GRACE_MS;
        const within = (from: number, to: number): number => Math.max(0, Math.min(end, to) - Math.max(turn.tStartMs, from));
        const ms = within(tStartMs - toleranceMs, tEndMs + toleranceMs);
        const supportMs = within(tStartMs - supportSlackMs, tEndMs + supportSlackMs);
        if (ms <= 0 || supportMs <= 0) continue;
        const sum = lit.get(turn.name) ?? { ms: 0, supportMs: 0, litMs: 0, lastStart: -Infinity };
        sum.ms += ms;
        sum.supportMs += supportMs;
        sum.litMs += within(tStartMs, Math.max(tEndMs, tStartMs + 1));
        sum.lastStart = Math.max(sum.lastStart, turn.tStartMs);
        lit.set(turn.name, sum);
      }
    }
    return lit;
  }

  /** Who was lit at `tMs`: of several, the one lit last; null for nobody. A short turn counts here: whether it is a
   *  flicker is for the caller to say. */
  nameAt(tMs: number): string | null {
    let latest: HintTurn | null = null;
    for (const log of this.turns.values()) {
      for (const turn of log) {
        if (turn.tStartMs > tMs || tMs >= (turn.tEndMs ?? turn.tStartMs + OPEN_TURN_GRACE_MS)) continue;
        if (!latest || turn.tStartMs >= latest.tStartMs) latest = turn;
      }
    }
    return latest?.name ?? null;
  }

  /** Turns held, per kind. */
  counts(): Record<string, number> {
    return Object.fromEntries([...this.turns].map(([kind, log]) => [kind, log.length]));
  }
}
