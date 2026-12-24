/**
 * A Teams call in which no sound stream arrives, although the page shows other people: the bot enters once more, on a
 * second page, and only when that page is let in does the first one leave.
 *
 * The seat the bot already has is never given up for a request that may wait in the lobby. A second request that is
 * refused, waits too long, or is no longer needed is withdrawn, and the bot stays where it is, under the same leave
 * rules. One attempt per meeting, whatever came of it.
 *
 * Knows no browser: opening the page, asking and taking over are given to it.
 */
import { SPEAKING_PAUSE_MS, type RemoteAudioActivitySnapshot } from '../orchestrator/aloneness/activity-tap.js';
import type { JoinOutcome } from '../orchestrator/ports.js';

/** `capture.teamsSecondEntrySec` in hot/settings.bounds.json: its bounds. */
export const SECOND_ENTRY_SEC = { min: 20, max: 600 } as const;
/** The longest the second request waits in the lobby. A caller's shorter lobby wait wins. */
export const SECOND_LOBBY_WAIT_MS = 120_000;
/** The longest the second request may take in all, its page load included. */
export const SECOND_ENTRY_LIMIT_MS = 210_000;
/** A second Teams page is opened only with this much memory free: a bot over its limit is killed, and the meeting with it. */
export const MEMORY_TO_ASK = 900 * 1024 ** 2;
/** A request under way is taken back below this. */
export const MEMORY_TO_WAIT = 200 * 1024 ** 2;
const POLL_MS = 1_500;
/** A page report older than this says nothing about now. */
const FRESH_MS = 30_000;

function wholeSeconds(env: NodeJS.ProcessEnv, name: string, fallback: number, warn: (m: string) => void): number {
  const raw = env[name]?.trim();
  if (!raw) return fallback;
  const value = Number(raw);
  if (Number.isInteger(value) && value >= SECOND_ENTRY_SEC.min && value <= SECOND_ENTRY_SEC.max) return value;
  warn(`${name}=${JSON.stringify(raw)} is not a whole number from ${SECOND_ENTRY_SEC.min} to ${SECOND_ENTRY_SEC.max}; using ${fallback}`);
  return fallback;
}

/** How long the bot waits for a sound stream before it enters again; undefined where it never does. */
export function secondEntryWaitMs(
  inv: { platform: string; authenticated?: boolean },
  env: NodeJS.ProcessEnv = process.env,
  warn: (message: string) => void = (message) => console.warn(`[bot] ${message}`),
): number | undefined {
  // A signed-in account that enters twice is one person on two devices, which Teams treats differently.
  if (inv.platform !== 'teams' || inv.authenticated) return undefined;
  // An unquoted `off` in a YAML file arrives as `false`.
  if (['off', 'false'].includes(env.VEXA_TEAMS_SECOND_ENTRY?.trim().toLowerCase() ?? '')) return undefined;
  return wholeSeconds(env, 'VEXA_TEAMS_SECOND_ENTRY_SEC', 45, warn) * 1000;
}

/** Whether anything at all has come from the others: a track, even a muted one, sound, or a named source. */
export function soundStreamCame(s: RemoteAudioActivitySnapshot): boolean {
  return s.firstTrackAt !== undefined || s.streamsPresentAt !== undefined
    || s.firstRemoteAudioAt !== undefined || s.lastRemoteSourceAt !== undefined;
}

/**
 * Whether to enter again now: for `waitMs` the page has shown another person, has marked others as speaking, and has
 * given no sound stream.
 *
 * Anything unknown means no. A room in which everybody is muted may give no stream at all, and the page has no sign for
 * "unmuted" that the bot can read; the voice mark on the tiles is the sign it reads. So a quiet room, or one whose
 * marks cannot be read, is never a reason, nor is an empty or unread participant list.
 */
export function secondEntryDue(s: RemoteAudioActivitySnapshot, now: number, waitMs: number): boolean {
  if (!s.available || s.firstReadyAt === undefined || soundStreamCame(s)) return false;
  if (s.tracksHeld !== 0 || s.streamsObservedAt === undefined || now - s.streamsObservedAt > FRESH_MS) return false;
  if (s.othersSince === undefined || s.rosterObservedAt === undefined || now - s.rosterObservedAt > FRESH_MS) return false;
  if (s.othersSpeakingSince === undefined || now - (s.othersSpokeAt ?? 0) > SPEAKING_PAUSE_MS) return false;
  return now - Math.max(s.firstReadyAt, s.othersSince, s.othersSpeakingSince) >= waitMs;
}

/** Why a call without a sound stream gave no reason to enter again; undefined where a stream came. */
export function whyNotTriggered(s: RemoteAudioActivitySnapshot): string | undefined {
  if (s.firstReadyAt === undefined || soundStreamCame(s)) return undefined;
  if (!s.mostOthers) return 'not triggered: nobody else shown';
  if (s.othersSpokeAt !== undefined) return 'not triggered: others spoke too briefly';
  return s.speakingReadable ? 'not triggered: nobody shown speaking' : 'not triggered: speaking not readable';
}

export type SecondEntryOutcome =
  | 'let_in'
  /** The second wait in the lobby ran out; the bot kept its first seat. */
  | 'second_lobby_timeout'
  /** The second request was refused; the bot kept its first seat. */
  | 'second_lobby_rejected'
  | 'second_join_failed'
  /** Not asked, or taken back: the container had too little memory left for a second page. */
  | 'not_enough_memory'
  /** Withdrawn: a sound stream came to the first page meanwhile. */
  | 'sound_arrived'
  /** Withdrawn: the page no longer shows anybody else. */
  | 'people_left'
  | 'meeting_ended';

/** What the meeting's record says about the second entry. */
export interface SecondEntryReport {
  why: 'no_sound_stream';
  /** Since the bot began to listen, when it asked or would have. */
  asked_after_ms: number;
  outcome: SecondEntryOutcome;
  /** From the request to its outcome. */
  took_ms: number;
}

/** A second request to enter, on a page of its own. */
export interface SecondSeat {
  /** Settles when Teams has answered. */
  answer: Promise<JoinOutcome>;
  /** Take the request back and close the page. */
  withdraw(): Promise<void>;
  /** The page is in the call: listen there, and leave with the first page. */
  takeOver(): Promise<void>;
}

export interface SecondEntry {
  start(): void;
  /** Ends the watch and takes a pending request back. Resolves once no second page is left behind. */
  stop(): Promise<void>;
  report(): SecondEntryReport | undefined;
}

export function createSecondEntry(options: {
  waitMs: number;
  snapshot(): RemoteAudioActivitySnapshot;
  /** Sound of the page is already being recorded: then it is not without a stream. */
  recorded(): boolean;
  /** Bytes the container may still take; undefined where it has no limit. */
  freeMemory?(): number | undefined;
  ask(): Promise<SecondSeat>;
  now?: () => number;
  log?: (message: string) => void;
}): SecondEntry {
  const now = options.now ?? Date.now;
  const log = options.log ?? ((message) => console.log(`[bot] second entry: ${message}`));
  let timer: ReturnType<typeof setInterval> | undefined;
  let stopped = false;
  let running: Promise<void> | undefined;
  let report: SecondEntryReport | undefined;
  let giveUp: ((outcome: SecondEntryOutcome) => void) | undefined;

  const short = (needed: number): boolean => (options.freeMemory?.() ?? Infinity) < needed;

  /** Why a request under way is no longer wanted. */
  const unwanted = (): SecondEntryOutcome | undefined => {
    const s = options.snapshot();
    if (stopped) return 'meeting_ended';
    if (soundStreamCame(s) || options.recorded()) return 'sound_arrived';
    // Said by the page, not concluded from one scan that could not read the names.
    if (s.rosterEmptySince !== undefined) return 'people_left';
    return undefined;
  };

  const enterAgain = async (askedAt: number, askedAfterMs: number): Promise<void> => {
    const withdrawn = new Promise<SecondEntryOutcome>((resolve) => { giveUp = resolve; });
    let limit: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<SecondEntryOutcome>((resolve) => {
      limit = setTimeout(() => resolve('second_lobby_timeout'), SECOND_ENTRY_LIMIT_MS);
    });
    let seat: SecondSeat | undefined;
    let outcome: SecondEntryOutcome;
    try {
      seat = await options.ask();
      const answered = seat.answer.then(outcomeOf, () => 'second_join_failed' as const);
      outcome = unwanted() ?? await Promise.race([answered, withdrawn, late]);
      // Let in, and no longer needed in the same moment: the first seat stays.
      if (outcome === 'let_in') outcome = unwanted() ?? outcome;
    } catch (e) {
      log(`the second page did not open: ${String((e as Error)?.name || 'error')}`);
      outcome = 'second_join_failed';
    } finally {
      clearTimeout(limit);
      giveUp = undefined;
    }
    report = { why: 'no_sound_stream', asked_after_ms: askedAfterMs, outcome, took_ms: now() - askedAt };
    log(outcome === 'let_in' ? 'let in; the first page leaves' : `${outcome}; the bot stays on its first page`);
    try {
      if (outcome === 'let_in') await seat!.takeOver();
      else await seat?.withdraw();
    } catch (e) { log(`${outcome === 'let_in' ? 'taking over' : 'withdrawing'} failed: ${String((e as Error)?.name || 'error')}`); }
  };

  const tick = (): void => {
    if (running) {
      const outcome = unwanted() ?? (short(MEMORY_TO_WAIT) ? 'not_enough_memory' : undefined);
      if (outcome) giveUp?.(outcome);
      return;
    }
    const s = options.snapshot(), at = now();
    if (stopped || options.recorded() || !secondEntryDue(s, at, options.waitMs)) return;
    if (short(MEMORY_TO_ASK)) {
      if (!report) log('no sound stream, but too little memory for a second page; the bot stays on its first page');
      report ??= { why: 'no_sound_stream', asked_after_ms: at - s.firstReadyAt!, outcome: 'not_enough_memory', took_ms: 0 };
      return;                                               // looked at again: memory may come free
    }
    log(`no sound stream for ${Math.round(options.waitMs / 1000)}s while others are shown speaking; asking to enter on a second page`);
    running = enterAgain(at, at - s.firstReadyAt!).finally(() => { clearInterval(timer); timer = undefined; });
  };

  return {
    start() {
      if (timer || stopped || running) return;
      timer = setInterval(tick, POLL_MS);
      timer.unref?.();
    },
    async stop() {
      stopped = true;
      if (!running) { clearInterval(timer); timer = undefined; return; }
      giveUp?.('meeting_ended');
      await running;
    },
    report: () => report,
  };
}

function outcomeOf(answer: JoinOutcome): SecondEntryOutcome {
  if (answer === 'admitted') return 'let_in';
  if (answer === 'rejected') return 'second_lobby_rejected';
  return answer === 'timeout' ? 'second_lobby_timeout' : 'second_join_failed';
}
