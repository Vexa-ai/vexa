/**
 * Leaving one person out of a Google Meet, frame by frame.
 *
 * Meet hands the bot a few audio channels and moves people between them, so a channel says nothing about whose voice
 * it carries. Whose it is, is read from the page: every quarter of a second it is scanned for who is shown speaking.
 * That display is late by a moment, so a frame is kept until the scans on both sides of it are in. The page stamps a
 * frame when it is full, so its sound began its own length before that, and it is judged from both ends. It goes on only
 * when everything around it points at one person, and that person did not refuse. Nobody can be shown speaking without
 * a tile, so whoever refused has to have one on the page all the while: without it, the light on somebody else proves
 * nothing. Two tiles of their name prove nothing either: one may be a namesake's while their own is hidden. In any
 * doubt the frame is dropped: a lost word of somebody else is the price for never passing on a word of the one who
 * refused.
 *
 * Pure: it has no clock and no timer. Frames and scans carry their own time, and either of them moves it on.
 */
import { lengthMs } from './frame-time.js';
import type { Frame } from './gate.js';
import { audible, nameKey, type LeftOutSeconds, type PersonFilter, type PersonFilterOptions, type Scan } from './person-filter.js';

/** How far before a frame's beginning and after its end everything has to agree. */
export const AROUND_MS = 750;
/** Scans further apart than this leave a hole nobody watched. */
const MAX_SCAN_GAP_MS = 600;
/** A scan older than this says nothing about now. */
const FRESH_MS = 2000;

/** The reasons this filter has not to pass a frame on. */
type Doubt = 'no_scans' | 'no_tile' | 'refused' | 'unclear' | 'quiet';

const tilesOf = (scan: Scan, key: string): number => scan.tiles.filter((name) => nameKey(name) === key).length;

export function createOnePersonFilter(opts: PersonFilterOptions): PersonFilter {
  let scans: Scan[] = [];
  let held: Frame[] = [];
  let voices: { channel: number; beganMs: number; endMs: number }[] = [];
  let now = 0;
  /** The longest frame so far. A voice that begins right after a frame is known only when its own frame is full. */
  let longestMs = 0;
  const seconds: LeftOutSeconds & { dropped: Record<Doubt, number> } =
    { passed: 0, dropped: { no_scans: 0, no_tile: 0, refused: 0, unclear: 0, quiet: 0 }, undecided: 0 };
  const secondsOf = (frames: readonly Frame[]): number => frames.reduce((n, f) => n + lengthMs(f.pcm) / 1000, 0);
  const beganMs = (frame: Frame): number => frame.tsMs - lengthMs(frame.pcm);

  /** The one person every scan allows from before `beganMs` until after `endMs`, or why there is none. */
  function speakerAt(beganMs: number, endMs: number): { person: string } | { doubt: Doubt } {
    const to = scans.findIndex((s) => s.tMs >= endMs + AROUND_MS);
    const from = scans.filter((s) => s.tMs <= beganMs - AROUND_MS).length - 1;   // the scans are in order of time
    if (from < 0 || to < 0) return { doubt: 'no_scans' };
    let person: string | undefined, before = scans[from], shownAtFrame = false;
    for (const s of scans.slice(from, to + 1)) {
      if (s.tMs - before.tMs > MAX_SCAN_GAP_MS) return { doubt: 'no_scans' };
      if ([...opts.out].some((key) => tilesOf(s, key) !== 1)) return { doubt: 'no_tile' };
      if (s.unnamed > 0 || s.lit.length > 1) return { doubt: 'unclear' };
      const [name] = s.lit;
      if (name !== undefined) {
        if (person !== undefined && nameKey(person) !== nameKey(name)) return { doubt: 'unclear' };
        person = name;
      }
      // Somebody has to be shown in the frame, right before or right after it, not only somewhere around it.
      if (before.tMs <= endMs && s.tMs >= beganMs) shownAtFrame ||= before.lit.length + s.lit.length > 0;
      before = s;
    }
    return person !== undefined && shownAtFrame && nameKey(person) ? { person } : { doubt: 'unclear' };
  }

  /** Whose sound this is, or why it may not go on. */
  function judge(frame: Frame): { person: string } | { doubt: Doubt } {
    const began = beganMs(frame), end = frame.tsMs;
    const speaker = speakerAt(began, end);
    if ('doubt' in speaker) return speaker;
    if (opts.out.has(nameKey(speaker.person))) return { doubt: 'refused' };
    const near = voices.filter((v) => v.endMs >= began - AROUND_MS && v.beganMs <= end + AROUND_MS);
    // Two channels with a voice are two people, whoever is shown. A silent channel may hold a voice too quiet to
    // count, so only the channel that is heard goes on.
    if (near.length > 0 && near.every((v) => v.channel === frame.channel)) return speaker;
    return { doubt: audible(frame.pcm) ? 'unclear' : 'quiet' };
  }

  function decide(frame: Frame): void {
    const speaker = judge(frame);
    if ('doubt' in speaker) {
      seconds.dropped[speaker.doubt] += secondsOf([frame]);
      opts.dropped?.(speaker.doubt);
      return;
    }
    seconds.passed += secondsOf([frame]);
    opts.release({ ...frame, name: speaker.person });
  }

  function listen(frame: Frame): void {
    longestMs = Math.max(longestMs, lengthMs(frame.pcm));
    if (audible(frame.pcm)) voices.push({ channel: frame.channel, beganMs: beganMs(frame), endMs: frame.tsMs });
  }

  function moveOn(tMs: number): void {
    now = Math.max(now, tMs);
    const lastScan = scans.at(-1)?.tMs ?? -Infinity;
    // Decided once a scan, and every voice that began in time, has passed it by, or once so late that no scan can prove
    // it any more.
    const passedBy = (f: Frame): number => f.tsMs + AROUND_MS + longestMs;
    const ready = (f: Frame): boolean => lastScan >= passedBy(f) || now > passedBy(f) + MAX_SCAN_GAP_MS;
    while (held.length && ready(held[0])) decide(held.shift()!);
    const oldest = Math.min(now, held[0]?.tsMs ?? now) - longestMs - 2 * AROUND_MS - MAX_SCAN_GAP_MS;
    scans = scans.filter((s) => s.tMs >= oldest);
    voices = voices.filter((v) => v.endMs >= oldest);
  }

  return {
    hears(frame) { listen(frame); moveOn(frame.tsMs); },
    hold(frame) {
      listen(frame);
      held.push(frame);
      moveOn(frame.tsMs);
    },
    scan(scan) {
      scans.push(scan);
      moveOn(scan.tMs);
    },
    sees(key, nowMs) {
      const last = scans.at(-1);
      return !!last && nowMs - last.tMs <= FRESH_MS && tilesOf(last, key) === 1;
    },
    forget() { seconds.undecided += secondsOf(held); held = []; },
    seconds: () => ({ ...seconds, dropped: { ...seconds.dropped }, undecided: seconds.undecided + secondsOf(held) }),
  };
}
