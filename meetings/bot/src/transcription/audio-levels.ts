/**
 * How loud a call was, on the meeting's last lifecycle event: the middle and the 10th percentile of the loudness
 * (RMS) of the frames at or above the silence level, and the seconds of finals whose text the speech client cut as
 * placed over silence, for the call and for each speaker lane. A quiet microphone is then told apart from a lane
 * that lost words after the call has ended. The level is no voice check: steady noise above it counts too.
 * Numbers only: no audio, no words, no names (a lane is `ch-<channel>`, its capture channel number, or `mixed`
 * where the call comes as one mixed stream; a channel past four digits is `ch-?`). A lane's `active_s` is about how
 * long that channel was heard. On the per-channel lane the seconds cut count every final, each second once; on a
 * mixed stream (Teams, mixed audio) they count each turn's last answer only.
 */
import type { HeardLevels } from '@vexa/transcribe-whisper';
import type { AudioLevels } from './lane.js';

/** The levels of a call that comes as one mixed stream: one lane, `mixed`. */
export function mixedLevels(levels: HeardLevels | undefined): AudioLevels | undefined {
  if (!levels) return undefined;
  return { activeRmsP50: levels.activeRmsP50, activeRmsP10: levels.activeRmsP10, overSilenceSec: levels.overSilenceSec,
    lanes: [{ lane: 'mixed', ...levels }] };
}

/** One terminal event is a bounded document. */
export const MAX_LANES_PER_EVENT = 64;

/** The lifecycle.v1 fragment for the terminal event, or undefined when no voiced audio was heard. */
export function audioLevelsReport(levels: AudioLevels | undefined): Record<string, unknown> | undefined {
  const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : 0);
  const lanes = (levels?.lanes ?? []).filter((l) => num(l.activeSec) > 0 || num(l.overSilenceSec) > 0);
  if (!levels || lanes.length === 0) return undefined;
  return {
    audio_levels: {
      active_rms_p50: num(levels.activeRmsP50),
      active_rms_p10: num(levels.activeRmsP10),
      over_silence_s: num(levels.overSilenceSec),
      lanes: lanes.slice(0, MAX_LANES_PER_EVENT).map((l) => ({
        lane: /^(ch-\d{1,4}|mixed)$/.test(String(l.lane)) ? String(l.lane) : 'ch-?',
        active_s: num(l.activeSec),
        active_rms_p50: num(l.activeRmsP50),
        active_rms_p10: num(l.activeRmsP10),
        over_silence_s: num(l.overSilenceSec),
      })),
    },
  };
}
