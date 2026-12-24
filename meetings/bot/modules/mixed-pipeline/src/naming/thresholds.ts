/**
 * Every bar a name must clear before a track is called by it, in one table.
 *
 * Each value can be overridden by its environment variable; a missing, empty, non-numeric or
 * non-positive value falls back to the default.
 */

/** Read a positive number from the environment, else the fallback. */
function envNumber(name: string, fallback: number): number {
  const raw = typeof process !== 'undefined' ? process.env?.[name] : undefined;
  const n = raw ? Number(raw) : NaN;
  return Number.isFinite(n) && n > 0 ? n : fallback;
}

// ── earning a name from evidence ────────────────────────────────────────────────────────────────

/** Separate coincidences a name must survive before it is believed. One is a coincidence. */
export const TRACK_NAME_CORROBORATIONS = envNumber('VEXA_TRACK_NAME_CORROBORATIONS', 2);
/** Shorter than this, a coincidence is not an episode: it is the tail of a lag correction. */
export const TRACK_NAME_MIN_EPISODE_MS = envNumber('VEXA_TRACK_NAME_MIN_EPISODE_MS', 600);
/** A single episode this long corroborates on its own. A quiet participant in a large room may
 *  speak once while the tiles are unambiguous and never again; duration is a second route to the
 *  same bar, not a lower bar: both share tests below still apply. */
export const TRACK_NAME_SOLO_EPISODE_MS = envNumber('VEXA_TRACK_NAME_SOLO_EPISODE_MS', 2500);
/** The winner's share of THIS TRACK's evidence. Below it the tiles disagree about who the track is. */
export const TRACK_NAME_MIN_SHARE = envNumber('VEXA_TRACK_NAME_MIN_SHARE', 0.7);
/** The winner's share of THIS NAME's evidence across all tracks. Below it two tracks both claim
 *  one person and neither may have them. */
export const TRACK_NAME_MIN_OWNER_SHARE = envNumber('VEXA_TRACK_NAME_OWNER_SHARE', 0.7);
/** How far behind the newest event evidence is integrated, so a late signal lands on its span. */
export const TRACK_NAME_SETTLE_MS = envNumber('VEXA_TRACK_NAME_SETTLE_MS', 3000);

// ── a second track for the same person (the source id rotated) ──────────────────────────────────
// UI lag bleeding onto the wrong person shows as many short episodes; a real rotation shows as
// fewer sustained ones. Total, count and mean length must all clear; the mean tells them apart.

export const TRACK_NAME_SUCCESSOR_MIN_SUPPORT_MS = envNumber('VEXA_TRACK_NAME_SUCCESSOR_MIN_SUPPORT_MS', 10_000);
export const TRACK_NAME_SUCCESSOR_EPISODES = envNumber('VEXA_TRACK_NAME_SUCCESSOR_EPISODES', 3);
export const TRACK_NAME_SUCCESSOR_AVG_EPISODE_MS = envNumber('VEXA_TRACK_NAME_SUCCESSOR_AVG_EPISODE_MS', 2000);
export const TRACK_NAME_SUCCESSOR_MIN_SHARE = envNumber('VEXA_TRACK_NAME_SUCCESSOR_MIN_SHARE', 0.9);

// ── the roster (who is in the room) ─────────────────────────────────────────────────────────────

/** Scans a roster name must appear in before elimination may use it. */
export const TRACK_NAME_ROSTER_SIGHTINGS = envNumber('VEXA_TRACK_NAME_ROSTER_SIGHTINGS', 2);
/** How long the roster must show no new name before it counts as settled. */
export const TRACK_NAME_ROSTER_SETTLE_MS = envNumber('VEXA_TRACK_NAME_ROSTER_SETTLE_MS', 5000);

// ── how the UI's signals sit on the audio clock ─────────────────────────────────────────────────

/** How far a lit tile trails the audio it describes. Measured against the transport's own
 *  account of who was audible, which is the clock names are matched to here. */
export const HINT_LAG_MS = envNumber('VEXA_TRACK_NAME_HINT_LAG_MS', 1000);
/** How far a caption trails the audio it describes. */
export const CAPTION_LAG_MS = envNumber('VEXA_TRACK_NAME_CAPTION_LAG_MS', 1000);
/** A lit tile with no successor and no explicit end stays lit this long. */
export const HINT_GRACE_MS = envNumber('VEXA_TRACK_NAME_HINT_GRACE_MS', 2500);
/** A caption describes roughly this much speech before its own timestamp. */
export const CAPTION_WINDOW_MS = envNumber('VEXA_TRACK_NAME_CAPTION_WINDOW_MS', 1500);

// ── memory bounds ───────────────────────────────────────────────────────────────────────────────

/** Intervals older than this behind the integrator are dropped; a long meeting must not grow. */
export const RETENTION_MS = 120_000;
/** Most recent tile events kept for the tie-break questions. */
export const HINT_EVENT_LIMIT = 20_000;
