/**
 * How long a stretch of audio holds a voice, judged by pitch instead of loudness.
 *
 * A quiet microphone and a noisy room can have the same level, and both rise and fall. What only a
 * voice has is a pitch with overtones that moves: vocal folds repeat 70 to 400 times a second and
 * drift all the time. Keys, breath and fans do not repeat; hum and beeps repeat without drifting; a
 * gliding tone has no overtones. Music with a melody in that range can still pass.
 */
const STEP = 0.032, SPAN = 0.064;
const MIN_PITCH = 70, MAX_PITCH = 400;
/** How alike two neighbouring periods must be. */
const PERIODIC = 0.5;
/** The steps of one voiced run follow each other within this pitch ratio. */
const GLIDE = 1.25;
/** Runs shorter than this many steps are chance likeness. */
const MIN_RUN = 3;
/** Across the audio, leaving out the lowest and highest tenth, a voice moves its pitch by more than
 *  this ratio. A hum or a knock on the same table does not. */
const PITCH_MOVES = 1.08;
/** Only runs whose own pitch moves by more than this ratio count: beeps step from one tone to the
 *  next, but each tone stays where it is. */
const RUN_MOVES = 1.015;
/** A tone or a whistle, also one that glides, is a single sine; a voice spreads its energy over
 *  overtones. One sine may hold at most the first share of the energy, and a second one, at another
 *  multiple of the pitch, has to hold at least the second. */
const PURE_TONE = 0.7, SECOND_TONE = 0.04;
/** Some vowels are nearly one sine for a moment, so only this share of the voiced steps needs overtones. */
const RICH_STEPS = 0.2;

/** Seconds of `pcm` that are voiced and no quieter than `minRms`. */
export function voicedSeconds(pcm: Float32Array, sampleRate: number, minRms: number): number {
  // Pitch lives below 1 kHz: average down to about 4 kHz, which also takes the hiss off.
  const by = Math.max(1, Math.round(sampleRate / 4000)), rate = sampleRate / by;
  const low = new Float32Array(Math.floor(pcm.length / by));
  for (let i = 0; i < low.length; i++) {
    let sum = 0;
    for (let k = 0; k < by; k++) sum += pcm[i * by + k];
    low[i] = sum / by;
  }
  // Take the rumble off as well: it is alike at every short distance.
  const wide = Math.round(rate / MIN_PITCH), flat = new Float32Array(low.length);
  for (let i = 0, sum = 0; i < low.length; i++) {
    sum += low[i] - (i >= wide ? low[i - wide] : 0);
    flat[i] = low[i] - sum / Math.min(i + 1, wide);
  }
  const step = Math.round(STEP * rate), span = Math.round(SPAN * rate);
  const from = Math.floor(rate / MAX_PITCH), to = Math.ceil(rate / MIN_PITCH);
  const rawStep = step * by, rawSpan = span * by;
  const voiced: number[] = [];
  let run: number[] = [], rich = 0, moving = 0, overtones = 0;
  const close = () => {
    if (run.length >= MIN_RUN) {
      voiced.push(...run);
      overtones += rich;
      if (Math.max(...run) / Math.min(...run) > RUN_MOVES) moving += run.length;
    }
    run = [];
    rich = 0;
  };
  for (let at = 0, raw = 0; at + span + to < flat.length; at += step, raw += rawStep) {
    let energy = 0;
    for (let i = raw; i < raw + rawSpan; i++) energy += pcm[i] * pcm[i];
    const pitch = Math.sqrt(energy / rawSpan) < minRms ? 0 : pitchAt(flat, at, span, from, to, rate);
    if (!pitch) { close(); continue; }
    const last = run[run.length - 1];
    if (last && Math.max(pitch, last) / Math.min(pitch, last) > GLIDE) close();
    run.push(pitch);
    if (hasOvertones(flat, at, span, pitch, rate)) rich++;
  }
  close();
  const pitches = voiced.slice().sort((a, b) => a - b), tenth = Math.floor(pitches.length / 10);
  if (!pitches.length || pitches[pitches.length - 1 - tenth] / pitches[tenth] < PITCH_MOVES) return 0;
  if (overtones < voiced.length * RICH_STEPS) return 0;
  return moving * STEP;
}

/** Whether the energy of the span is shared by at least two sines at multiples of its pitch. */
function hasOvertones(x: Float32Array, at: number, span: number, pitch: number, rate: number): boolean {
  let own = 0, first = 0, second = 0;
  for (let i = 0; i < span; i++) own += x[at + i] * x[at + i];
  for (let k = 1; k * pitch < rate / 2; k++) {
    let share = 0;
    for (let off = -3; off <= 3; off++) {
      const w = (2 * Math.PI * k * pitch * (1 + off / 100)) / rate;
      const turnC = Math.cos(w), turnS = Math.sin(w);
      let c = 1, s = 0, cc = 0, cs = 0, xc = 0, xs = 0;
      for (let i = 0; i < span; i++) {
        const v = x[at + i], next = c * turnC - s * turnS;
        cc += c * c; cs += c * s; xc += v * c; xs += v * s;
        s = s * turnC + c * turnS; c = next;
      }
      const ss = span - cc;
      const det = cc * ss - cs * cs;
      if (det > 0) share = Math.max(share, (ss * xc * xc - 2 * cs * xc * xs + cc * xs * xs) / (det * own));
    }
    if (share > first) { second = first; first = share; } else if (share > second) second = share;
  }
  return first <= PURE_TONE && second >= SECOND_TONE;
}

/** The pitch (Hz) of the span at `at`, or 0 when it does not repeat. */
function pitchAt(x: Float32Array, at: number, span: number, from: number, to: number, rate: number): number {
  const alike = new Float32Array(to + 2);
  let own = 0;
  for (let i = 0; i < span; i++) own += x[at + i] * x[at + i];
  if (own === 0) return 0;
  for (let lag = 1; lag <= to + 1 && at + lag + span <= x.length; lag++) {
    let both = 0, other = 0;
    for (let i = 0; i < span; i++) { both += x[at + i] * x[at + i + lag]; other += x[at + i + lag] * x[at + i + lag]; }
    alike[lag] = other > 0 ? both / Math.sqrt(own * other) : 0;
  }
  let best = 0, dip = 1;
  for (let lag = 2; lag <= to; lag++) {
    dip = Math.min(dip, alike[lag - 1]);
    // A peak counts only after a dip: noise with no treble is alike at short distances, falling steadily.
    if (lag < from || dip > 0.3 || alike[lag] < alike[lag - 1] || alike[lag] < alike[lag + 1]) continue;
    // The first period, not a multiple of it: a later peak has to be clearly better.
    if (alike[lag] >= PERIODIC && alike[lag] > (best ? alike[best] + 0.08 : 0)) best = lag;
  }
  if (!best) return 0;
  const a = alike[best - 1], b = alike[best], c = alike[best + 1], bend = a - 2 * b + c;
  return rate / (best + (bend ? (0.5 * (a - c)) / bend : 0));
}
