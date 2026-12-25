/**
 * Voice that was heard and got no text, and how loud a call was: the words every lane uses to record such a
 * stretch, and a count of frame levels. Numbers only: no audio and no text is kept.
 */

/** Why a stretch is recorded as missing when a voice was heard in it and no text came of it: the stretch was
 *  answered and no text was kept, the text that came back was cut as placed over silence, or the stretch was
 *  too quiet to be sent at all. */
export const VOICE_WITHOUT_TEXT = 'voice heard, no text kept';
export const VOICE_TEXT_OVER_SILENCE = 'voice heard, its text cut as over silence';
export const VOICE_UNDER_SEND_LEVEL = 'voice heard, too quiet to send';
/** The least voice (seconds, by pitch) a stretch must hold to be recorded so. */
export const VOICE_WITHOUT_TEXT_SEC = 1;

/** The words a speech model writes, alone or in brackets, for music it heard (English, French, Spanish,
 *  Italian, German, Dutch, Polish, Russian, Turkish, Japanese, Chinese, Korean). */
const MUSIC_WORDS = new Set(['music', 'musique', 'm\u00fasica', 'musica', 'musik', 'muziek', 'muzyka',
  '\u043c\u0443\u0437\u044b\u043a\u0430', 'm\u00fczik', '\u97f3\u697d', '\u97f3\u4e50', '\uc74c\uc545']);
/** Whether an answer only marks music ("[Music]", "\u266a \u266a"): a melody passes the pitch check. */
export function isMusicMarker(text: string): boolean {
  const core = text.toLowerCase().replace(/[\s[\](){}*\u266a\u266b\u266c.!\u2026-]+/gu, '');
  return core ? MUSIC_WORDS.has(core) : /[\u266a\u266b\u266c]/u.test(text);
}

/** Frame levels are counted in steps of 1/100 of a decade from 1e-4 to 1. */
export const LEVEL_STEPS = 400;
const LEVEL_FLOOR_LOG = -4;
export const levelStep = (level: number): number =>
  Math.min(LEVEL_STEPS - 1, Math.max(0, Math.floor((Math.log10(level) - LEVEL_FLOOR_LOG) * 100)));
/** The level under which `share` of the counted samples lie (the middle of its step), to four decimals; 0 when none. */
export function levelAt(steps: Float64Array, share: number): number {
  const total = steps.reduce((n, v) => n + v, 0);
  if (total <= 0) return 0;
  let seen = 0;
  for (let i = 0; i < steps.length; i++) {
    seen += steps[i];
    if (seen >= share * total) return Math.round(10 ** ((i + 0.5) / 100 + LEVEL_FLOOR_LOG) * 1e4) / 1e4;
  }
  return 0;
}

/** How loud the frames at or above a level were, and how much audio was cut as over silence. */
export interface HeardLevels {
  activeSec: number;
  activeRmsP50: number;
  activeRmsP10: number;
  overSilenceSec: number;
}

/** Counts frame levels and samples cut as over silence for one stream. */
export class LevelCount {
  readonly steps = new Float64Array(LEVEL_STEPS);
  /** Samples cut as over silence. */
  overSilence = 0;

  constructor(private readonly sampleRate: number, private readonly minRms: number) {}

  /** One frame of audio; counted only when its level is at or above the floor. */
  addFrame(pcm: Float32Array): void {
    if (pcm.length === 0) return;
    let sum = 0;
    for (let i = 0; i < pcm.length; i++) sum += pcm[i] * pcm[i];
    const level = Math.sqrt(sum / pcm.length);
    if (level >= this.minRms) this.steps[levelStep(level)] += pcm.length;
  }

  levels(): HeardLevels {
    const sec = (n: number) => Math.round((n / this.sampleRate) * 10) / 10;
    return {
      activeSec: sec(this.steps.reduce((n, v) => n + v, 0)),
      activeRmsP50: levelAt(this.steps, 0.5),
      activeRmsP10: levelAt(this.steps, 0.1),
      overSilenceSec: sec(this.overSilence),
    };
  }
}
