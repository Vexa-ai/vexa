/**
 * The rule for a bot that has heard nobody since it began to listen: people may simply not have come yet, so it waits
 * longer than it does after a conversation that has fallen silent.
 */
import type { RemoteAudioActivitySnapshot } from './activity-tap.js';
import { deafCaptureGuardAdapter } from './deaf-capture-guard.js';
import { silenceAlonenessAdapter, type AlonenessAdapter } from './verdict.js';

/** `capture.neverHeardWindowMs` in hot/settings.bounds.json: its default and its bounds. */
export const NEVER_HEARD_WINDOW_MS = { default: 15 * 60 * 1000, min: 10 * 60 * 1000, max: 4 * 60 * 60 * 1000 } as const;

/** Where the page's streams are mixed: the lanes on which a bot alone from the start hears nothing at all. With an
 *  official source that is so on every platform. */
const PLATFORMS: readonly string[] = ['zoom', 'teams', 'jitsi'];

/**
 * How long a bot that never heard anybody waits, counted from when it first began to listen. Undefined where the
 * ordinary silence window decides alone: on every other platform's page, and when the invocation brings its own window.
 *
 * Read when the meeting starts, after a launch's hot settings are in `env`. Never shorter than the ordinary window.
 */
export function resolveNeverHeardWindowMs(
  platform: string,
  explicitEveryoneLeftTimeout: number | undefined,
  silenceWindowMs: number,
  env: NodeJS.ProcessEnv = process.env,
  warn: (message: string) => void = (message) => console.warn(`[bot] ${message}`),
  officialSource = false,
): number | undefined {
  // An invocation's window that is no positive number was not taken, so the two differ.
  if (!(officialSource || PLATFORMS.includes(platform)) || silenceWindowMs === explicitEveryoneLeftTimeout) return undefined;
  const raw = env.BOT_NEVER_HEARD_WINDOW_MS?.trim();
  let windowMs: number = NEVER_HEARD_WINDOW_MS.default;
  if (raw) {
    const value = Number(raw);
    if (Number.isInteger(value) && value >= NEVER_HEARD_WINDOW_MS.min && value <= NEVER_HEARD_WINDOW_MS.max) windowMs = value;
    else warn(`BOT_NEVER_HEARD_WINDOW_MS=${JSON.stringify(raw)} is not a whole number of milliseconds from`
      + ` ${NEVER_HEARD_WINDOW_MS.min} to ${NEVER_HEARD_WINDOW_MS.max}; using ${windowMs}`);
  }
  return Math.max(windowMs, silenceWindowMs);
}

const neverHeard = (s: RemoteAudioActivitySnapshot): boolean =>
  s.firstRemoteAudioAt === undefined && s.lastRemoteSourceAt === undefined;

/**
 * The silence rule with the longer wait in it. Once anybody was heard, and while connected streams deliver nothing,
 * it is the silence rule: the deaf-capture guard times its repair and its leave by the ordinary window.
 */
export function createNeverHeardAdapter(neverHeardWindowMs: number): AlonenessAdapter {
  return {
    name: 'never-heard',
    evaluate(snapshot, now, windowMs) {
      if (!snapshot.available || snapshot.firstReadyAt === undefined || !neverHeard(snapshot)
        || deafCaptureGuardAdapter.evaluate(snapshot, now, windowMs) === 'capture-fault') {
        return silenceAlonenessAdapter.evaluate(snapshot, now, windowMs);
      }
      return now - snapshot.firstReadyAt >= neverHeardWindowMs ? 'alone' : 'not-alone';
    },
  };
}
