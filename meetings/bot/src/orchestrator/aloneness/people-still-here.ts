/**
 * The rule for a silent call that the page still shows people in: while a fresh head count names somebody besides
 * the bot, silence ends the meeting only after a longer time of its own. Off unless a deployment or a launch sets it.
 *
 * It reads counts only, never a name.
 */
import type { RemoteAudioActivitySnapshot } from './activity-tap.js';
import { deafCaptureGuardAdapter } from './deaf-capture-guard.js';
import { DEFAULT_ROSTER_STALENESS_MS } from './roster.js';
import type { AlonenessAdapter } from './verdict.js';

/** `capture.peopleStillHereWindowMs` in hot/settings.bounds.json: 0 is off; when on, a value from `min` to `max`. */
export const PEOPLE_STILL_HERE_WINDOW_MS = { default: 0, min: 10 * 60 * 1000, max: 2 * 60 * 60 * 1000 } as const;

/**
 * How long silence may last while the page names somebody besides the bot. Undefined when the rule is off: at 0, at a
 * missing or bad value, and when the invocation brings its own window, which then decides alone.
 *
 * Read when the meeting starts, after a launch's hot settings are in `env`.
 */
export function resolvePeopleStillHereWindowMs(
  explicitEveryoneLeftTimeout: number | undefined,
  silenceWindowMs: number,
  env: NodeJS.ProcessEnv = process.env,
  warn: (message: string) => void = (message) => console.warn(`[bot] ${message}`),
): number | undefined {
  // An invocation's window that is no positive number was not taken, so the two differ.
  if (silenceWindowMs === explicitEveryoneLeftTimeout) return undefined;
  const raw = env.BOT_PEOPLE_STILL_HERE_WINDOW_MS?.trim();
  if (!raw) return undefined;
  const value = Number(raw);
  if (value === 0) return undefined;
  if (Number.isInteger(value) && value >= PEOPLE_STILL_HERE_WINDOW_MS.min && value <= PEOPLE_STILL_HERE_WINDOW_MS.max) {
    return value;
  }
  warn(`BOT_PEOPLE_STILL_HERE_WINDOW_MS=${JSON.stringify(raw)} is neither 0 nor a whole number of milliseconds from`
    + ` ${PEOPLE_STILL_HERE_WINDOW_MS.min} to ${PEOPLE_STILL_HERE_WINDOW_MS.max}; the rule stays off`);
  return undefined;
}

/** The page's last count, if it is fresh, names somebody other than the bot. Unnamed surfaces alone do not. */
const namedOtherShown = (s: RemoteAudioActivitySnapshot, now: number, stalenessMs: number): boolean =>
  s.othersSince !== undefined && s.rosterObservedAt !== undefined && now - s.rosterObservedAt <= stalenessMs;

/** The last time anybody was heard, by captured sound or by the transport naming a sounding source. */
const lastSoundAt = (s: RemoteAudioActivitySnapshot): number | undefined =>
  s.lastRemoteSourceAt === undefined ? s.lastRemoteAudioAt
    : s.lastRemoteAudioAt === undefined ? s.lastRemoteSourceAt
      : Math.max(s.lastRemoteAudioAt, s.lastRemoteSourceAt);

/**
 * Holds the bot (`not-alone`) while a fresh count names somebody besides it and the last sound is younger than
 * `windowMs`; otherwise it has no say (`alone`). It has no say either while capture is unavailable, which the other
 * rules hold, or while connected streams deliver nothing, which the deaf-capture guard repairs and ends.
 */
export function createPeopleStillHereAdapter(
  windowMs: number,
  rosterStalenessMs: number = DEFAULT_ROSTER_STALENESS_MS,
): AlonenessAdapter {
  return {
    name: 'people-still-here',
    evaluate(snapshot, now, silenceWindowMs) {
      if (!snapshot.available || !namedOtherShown(snapshot, now, rosterStalenessMs)) return 'alone';
      if (deafCaptureGuardAdapter.evaluate(snapshot, now, silenceWindowMs) === 'capture-fault') return 'alone';
      const heardAt = lastSoundAt(snapshot);
      return heardAt !== undefined && now - heardAt < windowMs ? 'not-alone' : 'alone';
    },
  };
}
