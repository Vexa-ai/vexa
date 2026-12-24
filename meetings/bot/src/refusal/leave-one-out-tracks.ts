/**
 * Leaving one person out of a Zoom meeting, channel by channel.
 *
 * Zoom's web client hands the bot one WebRTC track for each person who has spoken, and a track was never seen to change
 * hands. So the question is not who speaks now, but whose track this is, and once that is sure the whole track goes on
 * or goes away. The track itself carries no name. The page only shows one active speaker, late, and sometimes keeps
 * showing the wrong one for as long as somebody else speaks. That a name is shown while a track sounds therefore proves
 * little. What counts here is an arrival: the display turns to a name shortly after exactly one track began to sound,
 * and while no other track is speaking whose owner is not sure. A track is somebody's after several arrivals for that
 * name, with none for another in between and none for that name while the track was silent.
 *
 * Until then a track is dropped, a new one from its first sample. A track that is surely the refused person's is out for
 * the rest of the meeting. What the display cannot tell is listed at `createTrackPersonFilter`.
 *
 * Pure: it has no clock and no timer. Frames, scans and `tick` carry their own time, and each of them moves it on.
 */
import { lengthMs } from './frame-time.js';
import type { Frame } from './gate.js';
import { audible, loudness, nameKey, type LeftOutSeconds, type PersonFilter, type PersonFilterOptions, type Scan } from './person-filter.js';

/** The longest the display is taken to run behind a voice. An assumption, not yet measured. Also the silence after
 *  which a track counts as beginning to sound again, so that one stretch of speech has one beginning. */
export const DISPLAY_LAG_MS = 3000;
/** How long a frame is kept: the display's delay and two scans, so that a wrong owner shows before the frame is gone. */
export const HOLD_MS = DISPLAY_LAG_MS + 500;
/** Tracks are looked for every 2 s, so a new one is heard this long after its owner began. An arrival waits for it:
 *  the display may have turned to somebody whose track is not captured yet. */
export const LATE_TRACK_MS = 3000;
/** Arrivals that make a track surely somebody's. One can be a coincidence of two people beginning at once, and a second
 *  one the same again. */
export const SURE_ARRIVALS = 3;
/** A name shown for less than this is a flicker. */
export const STEADY_MS = 500;
/** Two names shown side by side for this long are two participants. Shorter, one may be the other's new name. */
export const TOGETHER_MS = 2000;
/** A track has to have sounded for this long before the display can be its doing. */
export const MIN_HEARD_MS = 500;
/** Whoever the display turns to is still speaking then, give or take this much. */
export const AT_ARRIVAL_MS = 500;
/** A track this much quieter than another one is a noisy microphone beside it, not a second voice. */
const NOISE_BESIDE = 0.1;
/** Scans further apart than this leave a hole nobody watched. */
const MAX_SCAN_GAP_MS = 1000;
/** A scan older than this says nothing about now. */
const FRESH_MS = 2000;
/** Nothing older than this is looked at again. */
const KEEP_MS = DISPLAY_LAG_MS + LATE_TRACK_MS + HOLD_MS + FRESH_MS;

/** The reasons this filter has not to pass a frame on. `refused`: its track is taken for a refused person's. `not_sure`:
 *  whose track it is, is not sure. `unclear`: the display contradicts what was known just now. `no_scans`: nobody watched
 *  the page. */
type Doubt = 'refused' | 'not_sure' | 'unclear' | 'no_scans';

interface Track {
  firstMs: number;
  lastMs: number;
  /** The name the latest arrivals agree on, how many they are, and when the first of them was. */
  name?: string;
  arrivals: number;
  sinceMs: number;
  /** Surely a refused person's: for the rest of the meeting. */
  gone: boolean;
}

/** The display turned to a name that it had not shown for a while. */
interface Arrival { key: string; tMs: number }

/** The active-speaker tile had no readable name. */
const UNREADABLE = '?';

const pair = (a: string, b: string): string => (a < b ? `${a}\n${b}` : `${b}\n${a}`);

/**
 * It cannot split a track: several people at one room device, or on one phone line, are one owner. A person connected
 * twice under two names is two participants. A refused person's voice in somebody else's microphone is that other
 * person's track. Two others of one name are never told apart, so neither of them goes on.
 */
export function createTrackPersonFilter(opts: PersonFilterOptions): Required<PersonFilter> {
  let now = -Infinity;
  let held: Frame[] = [];
  const tracks = new Map<number, Track>();
  /** When a track began to sound after a silence. `used`: an arrival was already read against it. */
  let begins: { channel: number; tMs: number; used: boolean }[] = [];
  let sounds: { channel: number; fromMs: number; toMs: number; level: number }[] = [];
  /** What the display showed, without a hole: '' for nobody. */
  let lights: { tMs: number; key: string }[] = [];
  let arrivals: Arrival[] = [];
  let latest: Scan | undefined;
  const spelling = new Map<string, string>();
  /** Since when two names have been on the page together, and those that were for long enough. One name on two tiles is
   *  a pair with itself: two participants of that name. */
  let together = new Map<string, number>();
  const apart = new Set<string>();
  const seconds: LeftOutSeconds & { dropped: Record<Doubt, number> } =
    { passed: 0, dropped: { refused: 0, not_sure: 0, unclear: 0, no_scans: 0 }, undecided: 0 };
  const secondsOf = (frames: readonly Frame[]): number => frames.reduce((n, f) => n + lengthMs(f.pcm) / 1000, 0);
  /** Counted for a measurement of the numbers above; nothing is decided by it. `sureAfter`: for each track that had its
   *  owner confirmed often enough, the seconds since it was first heard. */
  const seen = { arrivals: 0, onOneTrack: 0, contrary: 0, tracks: 0, sureAfter: [] as number[] };

  function drop(frame: Frame, why: Doubt): void {
    seconds.dropped[why] += secondsOf([frame]);
    opts.dropped?.(why);
  }

  function soundedMs(channel: number, fromMs: number, toMs: number): number {
    return sounds.filter((s) => s.channel === channel)
      .reduce((ms, s) => ms + Math.max(0, Math.min(s.toMs, toMs) - Math.max(s.fromMs, fromMs)), 0);
  }

  /** The loudest a track was in this time; 0 for silence. */
  function levelIn(channel: number, fromMs: number, toMs: number): number {
    return sounds.reduce((most, s) => (s.channel === channel && s.toMs > fromMs && s.fromMs < toMs ? Math.max(most, s.level) : most), 0);
  }

  /** At this arrival the track speaks, and no other does that may be the one shown. */
  function speaksAlone(channel: number, { key, tMs }: Arrival): boolean {
    const from = tMs - AT_ARRIVAL_MS, to = tMs + AT_ARRIVAL_MS;
    const own = levelIn(channel, from, to);
    return own > 0 && [...tracks].every(([other, t]) => other === channel || (isSure(t) && t.name !== key)
      || levelIn(other, from, to) < own * NOISE_BESIDE);
  }

  /** A track other than `except` that is taken for this person sounded just before this moment. */
  function explained(key: string, tMs: number, except?: number): boolean {
    return [...tracks].some(([channel, t]) => channel !== except && t.name === key
      && soundedMs(channel, tMs - DISPLAY_LAG_MS, tMs) > 0);
  }

  function beganBefore({ tMs }: Arrival): number[] {
    return begins.filter((b) => !b.used && b.tMs <= tMs && b.tMs >= tMs - DISPLAY_LAG_MS).map((b) => b.channel);
  }

  function isGone(t: Track): boolean {
    t.gone ||= !!t.name && opts.out.has(t.name) && t.arrivals >= SURE_ARRIVALS;
    return t.gone;
  }

  /** The track has one owner, who is surely nobody that is left out. */
  function isSure(t: Track): boolean {
    if (t.gone || !t.name || t.arrivals < SURE_ARRIVALS || opts.out.has(t.name)) return false;
    if (apart.has(pair(t.name, t.name))) return false;
    // One person has one track. After a rejoin they have a new one and the old one stays silent.
    for (const other of tracks.values()) {
      if (other !== t && other.name === t.name && other.lastMs >= t.sinceMs && t.lastMs >= other.sinceMs) return false;
    }
    // A name never seen beside the refused person's may be that person's new name.
    return [...opts.out].every((key) => apart.has(pair(key, t.name!)));
  }

  function arrivedFor(channel: number, { key, tMs }: Arrival): void {
    const t = tracks.get(channel)!;
    const hadOwner = t.name !== undefined;
    seen.onOneTrack++;
    if (hadOwner && t.name !== key) seen.contrary++;
    if (isGone(t)) return;
    if (t.name === key) {
      if (++t.arrivals === SURE_ARRIVALS) seen.sureAfter.push((tMs - t.firstMs) / 1000);
      return;
    }
    Object.assign(t, { name: key, arrivals: 1, sinceMs: tMs });
    if (!hadOwner) return;
    const wrong = held.filter((f) => f.channel === channel);
    held = held.filter((f) => f.channel !== channel);
    for (const f of wrong) drop(f, opts.out.has(key) ? 'refused' : 'not_sure');
  }

  /** Read an arrival once every track that could have caused it had time to be heard. */
  function settle(arrival: Arrival): void {
    seen.arrivals++;
    // The display turned to this name and the track taken for it was silent: it was taken for the wrong one.
    for (const [channel, t] of tracks) {
      if (t.name === arrival.key && !t.gone && soundedMs(channel, arrival.tMs - DISPLAY_LAG_MS, arrival.tMs) === 0) {
        Object.assign(t, { name: undefined, arrivals: 0 });
      }
    }
    let channels = beganBefore(arrival);
    for (const b of begins) if (b.tMs <= arrival.tMs && b.tMs >= arrival.tMs - DISPLAY_LAG_MS) b.used = true;
    const lateTrack = [...tracks.values()].some((t) => t.firstMs > arrival.tMs && t.firstMs <= arrival.tMs + LATE_TRACK_MS);
    if (lateTrack) return;
    // Several began: whoever is surely somebody else did not turn the display to this name.
    if (channels.length > 1) {
      channels = channels.filter((c) => { const t = tracks.get(c)!; return !(isSure(t) && t.name !== arrival.key); });
    }
    if (channels.length !== 1) return;
    const [channel] = channels;
    if (explained(arrival.key, arrival.tMs, channel)) return;
    if (soundedMs(channel, arrival.tMs - DISPLAY_LAG_MS, arrival.tMs) < MIN_HEARD_MS) return;
    if (!speaksAlone(channel, arrival)) return;
    arrivedFor(channel, arrival);
  }

  /** The page went unwatched while an arrival was open: a track it may contradict starts over. */
  function hole(): void {
    for (const a of arrivals) {
      for (const channel of beganBefore(a)) {
        const t = tracks.get(channel)!;
        if (!isGone(t) && t.name !== a.key) Object.assign(t, { name: undefined, arrivals: 0 });
      }
    }
    arrivals = [];
  }

  function doubtOf(frame: Frame): Doubt | undefined {
    const t = tracks.get(frame.channel);
    if (t && (isGone(t) || (t.name && opts.out.has(t.name)))) return 'refused';
    const from = frame.tsMs, to = from + HOLD_MS;
    if (!lights.length || lights[0].tMs > from || lights.at(-1)!.tMs < to) return 'no_scans';
    if (!t || !isSure(t)) return 'not_sure';
    // The display turned to somebody else as this track began, and nothing else explains it yet.
    if (arrivals.some((a) => a.key !== t.name && beganBefore(a).includes(frame.channel)
      && !explained(a.key, a.tMs, frame.channel))) return 'unclear';
    // Whoever refused is shown speaking and no track of theirs sounds: it may be any of them.
    if (lights.some((l) => l.tMs >= from && opts.out.has(l.key) && !explained(l.key, l.tMs))) return 'unclear';
    return undefined;
  }

  function moveOn(tMs: number): void {
    now = Math.max(now, tMs);
    const lastScan = lights.at(-1)?.tMs ?? -Infinity;
    if (now - lastScan > MAX_SCAN_GAP_MS) hole();
    while (arrivals.length && lastScan >= arrivals[0].tMs + LATE_TRACK_MS) settle(arrivals.shift()!);
    // Decided once a scan has passed it by, or once so late that no scan can prove it any more.
    const isDue = (f: Frame): boolean => lastScan >= f.tsMs + HOLD_MS || now > f.tsMs + HOLD_MS + FRESH_MS;
    const due = held.filter(isDue);
    held = held.filter((f) => !isDue(f));
    for (const frame of due) {
      const why = doubtOf(frame);
      if (why) { drop(frame, why); continue; }
      seconds.passed += secondsOf([frame]);
      const owner = tracks.get(frame.channel)!.name!;
      opts.release({ ...frame, name: spelling.get(owner) ?? owner });
    }
    const oldest = now - KEEP_MS;
    begins = begins.filter((b) => b.tMs >= oldest);
    sounds = sounds.filter((s) => s.toMs >= oldest);
    lights = lights.filter((l) => l.tMs >= oldest);
  }

  function hears(frame: Frame): void {
    const fromMs = frame.tsMs, toMs = fromMs + lengthMs(frame.pcm);
    if (audible(frame.pcm)) {
      const t = tracks.get(frame.channel)
        ?? { firstMs: fromMs, lastMs: -Infinity, arrivals: 0, sinceMs: 0, gone: false };
      if (!tracks.has(frame.channel)) { tracks.set(frame.channel, t); seen.tracks++; }
      if (fromMs - t.lastMs >= DISPLAY_LAG_MS) begins.push({ channel: frame.channel, tMs: fromMs, used: false });
      t.lastMs = Math.max(t.lastMs, toMs);
      sounds.push({ channel: frame.channel, fromMs, toMs, level: loudness(frame.pcm) });
    }
    moveOn(toMs);
  }

  function noteTogether(keys: string[], tMs: number): void {
    const still = new Map<string, number>();
    keys.forEach((a, i) => {
      for (const b of keys.slice(i + 1)) {
        const id = pair(a, b);
        if (apart.has(id)) continue;
        const since = together.get(id) ?? tMs;
        if (tMs - since >= TOGETHER_MS) apart.add(id); else still.set(id, since);
      }
    });
    together = still;
  }

  return {
    hears,
    hold(frame) {
      held.push(frame);
      hears(frame);
    },
    scan(scan) {
      const before = lights.at(-1);
      if (before && scan.tMs <= before.tMs) return;
      // A large and a small picture of one speaker are one name.
      const names = [...new Set(scan.lit.map(nameKey))];
      const key = scan.unnamed > 0 || names.length > 1 || names[0] === '' ? UNREADABLE : names[0] ?? '';
      if (!before || scan.tMs - before.tMs > MAX_SCAN_GAP_MS) {
        hole();
        lights = [];
        together.clear();
      } else {
        arrivals = arrivals.filter((a) => a.key === key || scan.tMs > a.tMs + STEADY_MS);
        // A name shown a moment ago only comes back, and one shown before the first scan may do so too.
        const recent = lights.filter((l) => l.tMs >= scan.tMs - DISPLAY_LAG_MS);
        const watched = lights[0].tMs <= scan.tMs - DISPLAY_LAG_MS;
        if (key && key !== UNREADABLE && watched && recent.every((l) => l.key !== key && l.key !== UNREADABLE)) {
          arrivals.push({ key, tMs: scan.tMs });
        }
      }
      lights.push({ tMs: scan.tMs, key });
      latest = scan;
      const shown = scan.tiles.map(nameKey).filter(Boolean);
      if (key && key !== UNREADABLE && !shown.includes(key)) shown.push(key);
      for (const n of [...scan.tiles, ...scan.lit]) spelling.set(nameKey(n), n.replace(/\s+/g, ' ').trim());
      noteTogether(shown, scan.tMs);
      moveOn(scan.tMs);
    },
    sees(key, nowMs) {
      if (!key || !latest || nowMs - latest.tMs > FRESH_MS) return false;
      const tiles = latest.tiles.filter((n) => nameKey(n) === key).length;
      // The active-speaker tile may be a second picture of somebody who has a tile too. Should it be somebody else of
      // the same name, both are left out, as a track is known only by its name.
      return tiles === 1 || (tiles === 0 && latest.lit.some((n) => nameKey(n) === key));
    },
    tick: moveOn,
    restarted() {
      for (const f of held) drop(f, 'not_sure');
      held = [];
      tracks.clear();
      begins = []; sounds = []; arrivals = [];
    },
    forget() { seconds.undecided += secondsOf(held); held = []; },
    seconds: () => ({ ...seconds, dropped: { ...seconds.dropped }, undecided: seconds.undecided + secondsOf(held) }),
    measured() {
      const after = seen.sureAfter.map((n) => `${n.toFixed(1)}s`).join(',') || '-';
      return `[bot] whose track is whose: arrivals=${seen.arrivals} on_one_track=${seen.onOneTrack} contrary=${seen.contrary}`
        + ` tracks=${seen.tracks} sure=${seen.sureAfter.length} sure_after=${after}`;
    },
  };
}
