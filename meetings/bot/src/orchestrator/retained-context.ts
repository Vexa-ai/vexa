/**
 * retained-context — who was in the meeting and when the platform showed them speaking, carried out
 * on the TERMINAL lifecycle.v1 event as `retained_context` (Vexa-ai/vexa#861).
 *
 * The page-side scanners observe display names and speaker transitions for the attribution lanes.
 * This collector listens to the same observations; it feeds nothing back, so naming and turn timing
 * are independent of it.
 *
 * WHAT A SPEAKER EVENT MEANS: the platform lit that participant's tile. It names a CONNECTION, not a
 * voice — a meeting room with one microphone is one participant and several people.
 *
 * Bounded by the contract: 256 participants, 1,024 events, 128 KiB serialized. What does not fit is
 * counted, never silently lost.
 */
import { nameKey } from '../refusal/person-filter.js';
import { randomBytes } from 'node:crypto';

export const RETAINED_MAX_PARTICIPANTS = 256;
export const RETAINED_MAX_EVENTS = 1_024;
export const RETAINED_MAX_BYTES = 128 * 1024;
const NAME_MAX_CODE_POINTS = 128;

/** A pause this short does not end a turn: a tile's outline flickers between words. A meeting that
 *  would overflow the caps is told with the next coarser value first, because a coarse timeline of
 *  the whole meeting says more than an exact one with a hole in the middle. */
const MERGE_GAPS_MS = [1_000, 2_000, 4_000] as const;

/** In-memory ceiling for raw transitions; far above what the report can carry. */
const RAW_MAX = 20_000;
const HEAD_KEEP = RETAINED_MAX_EVENTS / 2;

/** Whether this deployment keeps who was there. Off unless RETAIN_PARTICIPANTS says so: it is a
 *  record of people, and whoever runs the deployment has to want it. */
export function retainsParticipants(env: NodeJS.ProcessEnv): boolean {
  return ['1', 'true', 'yes', 'on'].includes((env.RETAIN_PARTICIPANTS ?? '').trim().toLowerCase());
}

export type SpeakerEventSource = 'dom-active' | 'dom-outline';

export interface RetainedParticipant {
  participant_key: string;
  display_name: string;
  identity_quality: 'platform_id' | 'ephemeral';
  first_seen_at: string;
  last_seen_at: string;
}

export interface RetainedSpeakerEvent {
  seq: number;
  participant_key: string;
  kind: 'started_speaking' | 'stopped_speaking';
  at: string;
  source: SpeakerEventSource;
}

export interface RetainedMeetingContext {
  schema_version: 1;
  participants: RetainedParticipant[];
  speaker_events: RetainedSpeakerEvent[];
  truncated: boolean;
  participants_dropped: number;
  speaker_events_dropped: number;
}

/** What the capture bridge calls. Neither method throws. */
export interface ParticipantObserver {
  /** The platform shows this participant in the room. */
  seen(name: string, tMs: number): void;
  /** The platform lit (`isEnd` false) or unlit this participant's tile. Repeats are heartbeats. */
  speaking(name: string, tMs: number, isEnd: boolean): void;
  /** This participant asked to be left out: remember neither the name nor when they spoke. */
  forget?(name: string): void;
}

export interface RetainedContextCollector extends ParticipantObserver {
  /** The lifecycle.v1 fragment, or undefined when nobody was ever observed. */
  report(): { retained_context: RetainedMeetingContext } | undefined;
}

interface Person { key: string; name: string; firstMs: number; lastMs: number; lit: boolean }
interface Transition { person: Person; start: boolean; t: number }

/** As a page shows it: NFC, runs of whitespace as one space, trimmed, at most 128 code points. Undefined for a
 *  name that is nothing. */
export function normalizeDisplayName(raw: unknown): string | undefined {
  if (typeof raw !== 'string') return undefined;
  const name = [...raw.normalize('NFC').replace(/\s+/g, ' ').trim()].slice(0, NAME_MAX_CODE_POINTS).join('').trim();
  return name || undefined;
}

/** Drop every stop→start pair of one participant that lies within `gapMs`. Input is time-ordered. */
function mergeShortPauses(events: readonly Transition[], gapMs: number): Transition[] {
  const lastStop = new Map<Person, number>();
  const removed = new Set<number>();
  events.forEach((e, i) => {
    if (!e.start) { lastStop.set(e.person, i); return; }
    const stop = lastStop.get(e.person);
    if (stop !== undefined && e.t - events[stop].t <= gapMs) { removed.add(stop); removed.add(i); }
    lastStop.delete(e.person);
  });
  return removed.size ? events.filter((_, i) => !removed.has(i)) : [...events];
}

export function createRetainedContextCollector(opts: {
  /** The bot's own display name: the bot is not a participant. */
  selfName?: string;
  source: SpeakerEventSource;
  /** The platform names ONE active speaker at a time and reports only who it is now (Zoom), so a
   *  turn that begins ends every other. */
  oneAtATime?: boolean;
}): RetainedContextCollector {
  const self = normalizeDisplayName(opts.selfName)?.toLowerCase();
  const people = new Map<string, Person>();
  const turnedAway = new Set<string>();
  let raw: Transition[] = [];
  let rawDropped = 0;

  function person(rawName: string, tMs: number): Person | undefined {
    const name = normalizeDisplayName(rawName);
    if (!name || name.toLowerCase() === self || !Number.isFinite(tMs)) return undefined;
    let p = people.get(name);
    if (!p) {
      if (people.size >= RETAINED_MAX_PARTICIPANTS) {
        // Bounded too: past this many distinct names the count is a floor, not a tally.
        if (turnedAway.size < RAW_MAX) turnedAway.add(name);
        return undefined;
      }
      // The scanners hand over a display name and no id that is stable for the whole meeting, so the
      // key is random and says so (`ephemeral`). Two people with one display name share it.
      p = { key: `p_${randomBytes(12).toString('hex')}`, name, firstMs: tMs, lastMs: tMs, lit: false };
      people.set(name, p);
    }
    p.firstMs = Math.min(p.firstMs, tMs);
    p.lastMs = Math.max(p.lastMs, tMs);
    return p;
  }

  function transition(p: Person, start: boolean, t: number): void {
    p.lit = start;
    raw.push({ person: p, start, t });
  }

  function compact(): void {
    raw = mergeShortPauses(raw, MERGE_GAPS_MS[0]);
    if (raw.length < RAW_MAX / 2) return;
    const excess = raw.length - RAW_MAX / 2;
    raw.splice(HEAD_KEEP, excess);
    rawDropped += excess;
  }

  function build(gapMs: number): RetainedMeetingContext {
    const ordered = [...raw].sort((a, b) => a.t - b.t);
    const merged = mergeShortPauses(ordered, gapMs);
    const events = merged.map((e, i): RetainedSpeakerEvent => ({
      seq: i + 1 + (i >= HEAD_KEEP ? rawDropped : 0),
      participant_key: e.person.key,
      kind: e.start ? 'started_speaking' : 'stopped_speaking',
      at: new Date(e.t).toISOString(),
      source: opts.source,
    }));
    const context: RetainedMeetingContext = {
      schema_version: 1,
      participants: [...people.values()].map((p) => ({
        participant_key: p.key,
        display_name: p.name,
        identity_quality: 'ephemeral',
        first_seen_at: new Date(p.firstMs).toISOString(),
        last_seen_at: new Date(p.lastMs).toISOString(),
      })),
      speaker_events: events,
      truncated: false,
      participants_dropped: turnedAway.size,
      speaker_events_dropped: rawDropped,
    };
    const dropMiddle = (count: number): void => {
      const n = Math.min(count, events.length);
      // The hole always opens behind the first half, so head and tail stay chronological.
      events.splice(Math.min(HEAD_KEEP, Math.floor((events.length - n) / 2)), n);
      context.speaker_events_dropped += n;
    };
    if (events.length > RETAINED_MAX_EVENTS) dropMiddle(events.length - RETAINED_MAX_EVENTS);
    const bytes = (): number => Buffer.byteLength(JSON.stringify(context), 'utf8');
    for (let size = bytes(); size > RETAINED_MAX_BYTES && events.length > 0; size = bytes()) {
      const perEvent = Buffer.byteLength(JSON.stringify(events[0]), 'utf8') + 1;
      dropMiddle(Math.max(1, Math.ceil((size - RETAINED_MAX_BYTES) / perEvent)));
    }
    // A full roster of long names in a multi-byte script exceeds the cap on its own.
    while (context.participants.length > 1 && bytes() > RETAINED_MAX_BYTES) {
      context.participants.pop();
      context.participants_dropped++;
    }
    context.truncated = context.participants_dropped > 0 || context.speaker_events_dropped > 0;
    return context;
  }

  return {
    seen(name, tMs) { person(name, tMs); },
    speaking(name, tMs, isEnd) {
      const p = person(name, tMs);
      if (!p || p.lit === !isEnd) return;   // a heartbeat, or the end of a turn that never began
      if (!isEnd && opts.oneAtATime) {
        for (const other of people.values()) if (other.lit) transition(other, false, tMs);
      }
      transition(p, !isEnd, tMs);
      if (raw.length > RAW_MAX) compact();
    },
    forget(rawName) {
      const key = nameKey(rawName);
      for (const p of [...people.values()].filter((q) => nameKey(q.name) === key)) {
        people.delete(p.name);
        raw = raw.filter((e) => e.person !== p);
      }
    },
    report() {
      if (people.size === 0) return undefined;
      let context = build(MERGE_GAPS_MS[0]);
      for (const gap of MERGE_GAPS_MS.slice(1)) {
        if (context.speaker_events_dropped === 0) break;
        context = build(gap);
      }
      return { retained_context: context };
    },
  };
}
