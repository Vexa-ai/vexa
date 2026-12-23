/**
 * From the model's per-frame scores to boundaries: which speakers each class means, how a wobble
 * is smoothed away, and what kind of boundary a change of speaker set is.
 *
 * Pure functions over arrays of numbers; no model, no audio.
 */

export interface BoundaryEvent {
  /** Audio time of the boundary, in ms. */
  tMs: number;
  /** Any change of the speaker set is a boundary, also one speaker directly after another. */
  kind: 'silence→speaker' | 'speaker→speaker' | 'speaker→silence' | 'overlap-onset' | 'overlap-offset';
  /** The model's confidence in the first frame after the boundary. */
  confidence: number;
}

/** A boundary and the speakers audible after it. */
export interface Edge { event: BoundaryEvent; speakers: Speakers }
export type Speakers = ReadonlyArray<number>;

/** The model's answer for one window: the likeliest class of each frame, and how likely it is. */
export interface FrameClasses { classes: number[]; confidences: number[] }

/** ≈ 52 ms: shorter than any real turn, so only wobbles are removed. */
const MIN_RUN_FRAMES = 4;
/** Windows overlap, so each boundary is seen by many runs, at slightly different times. One this close
 *  after the last reported one is taken for the same. */
const SAME_BOUNDARY_MS = 100;

/** The speakers each class stands for: silence, one speaker, two at once. */
const SPEAKERS_BY_CLASS: ReadonlyArray<Speakers> = [
  [],      // 0: silence
  [1],     // 1
  [2],     // 2
  [3],     // 3
  [1, 2],  // 4
  [1, 3],  // 5
  [2, 3],  // 6
];

/** Scores (`frames` rows of `width` classes) → the best class of each frame and its softmax. */
export function classifyFrames(scores: ArrayLike<number>, frames: number, width: number): FrameClasses {
  const classes: number[] = [];
  const confidences: number[] = [];
  for (let row = 0; row < frames * width; row += width) {
    let best = 0;
    for (let c = 1; c < width; c++) if (scores[row + c] > scores[row + best]) best = c;
    let sum = 0;
    for (let c = 0; c < width; c++) sum += Math.exp(scores[row + c] - scores[row + best]);
    classes.push(best);
    confidences.push(1 / sum);
  }
  return { classes, confidences };
}

/**
 * The boundaries of one window that were not reported yet.
 *
 * `startMs` is the audio time of frame 0. Only the first `heardFrames` hold audio; the rest is padding,
 * whose silence is no boundary. `last` is the last boundary reported.
 */
export function boundariesIn(
  { classes, confidences }: FrameClasses, startMs: number, frameMs: number, heardFrames: number, last: Edge | undefined,
): Edge[] {
  const smoothed = despeckle(medianFilter3(classes), MIN_RUN_FRAMES);
  const edges: Edge[] = [];
  const add = (tMs: number, frame: number, before: Speakers): void => {
    const speakers = SPEAKERS_BY_CLASS[smoothed[frame]];
    last = { event: { tMs, kind: boundaryKind(before, speakers), confidence: confidences[frame] }, speakers };
    edges.push(last);
  };

  for (let f = 1; f < heardFrames; f++) {
    if (smoothed[f] === smoothed[f - 1]) continue;
    const tMs = startMs + f * frameMs;
    if (last && tMs - last.event.tMs <= SAME_BOUNDARY_MS) continue;
    add(tMs, f, SPEAKERS_BY_CLASS[smoothed[f - 1]]);
    if (process.env.VEXA_SEG_DEBUG) logCut(edges[edges.length - 1].event, smoothed, f);
  }

  // Only a boundary opens a turn, and what is audible now may have had none: speech that was already
  // going on at the first frame, or a pause shorter than SAME_BOUNDARY_MS. Then it is reported here, at
  // the start of the current run of frames and always after the last boundary.
  const now = heardFrames - 1;
  const before = last?.speakers ?? [];
  if (now >= 0 && !sameSpeakers(before, SPEAKERS_BY_CLASS[smoothed[now]])) {
    let first = now;
    while (first > 0 && smoothed[first - 1] === smoothed[now]) first--;
    add(Math.max(startMs + first * frameMs, last ? last.event.tMs + 1 : -Infinity), first, before);
  }
  return edges;
}

function sameSpeakers(a: Speakers, b: Speakers): boolean {
  return a.length === b.length && b.every((speaker) => a.includes(speaker));
}

/** Previous speakers → current speakers → the boundary it is. */
function boundaryKind(before: Speakers, after: Speakers): BoundaryEvent['kind'] {
  if (before.length === 0) return 'silence→speaker';
  if (after.length === 0) return 'speaker→silence';
  if (after.length > before.length) return 'overlap-onset';
  if (after.length < before.length) return 'overlap-offset';
  return 'speaker→speaker';
}

/** Replace each frame by the median of itself and its neighbours. */
function medianFilter3(classes: number[]): number[] {
  return classes.map((b, i) => {
    const a = classes[Math.max(0, i - 1)];
    const c = classes[Math.min(classes.length - 1, i + 1)];
    return a + b + c - Math.min(a, b, c) - Math.max(a, b, c);
  });
}

/** Fold a run shorter than `minRun` frames into the run before it: a brief flip inside one speaker's
 *  speech is no turn. */
function despeckle(classes: number[], minRun: number): number[] {
  const out = classes.slice();
  for (let start = 0, end = 0; start < out.length; start = end) {
    while (end < out.length && out[end] === out[start]) end++;
    if (end - start < minRun && start > 0) out.fill(out[start - 1], start, end);
  }
  return out;
}

/** VEXA_SEG_DEBUG: a cut between speakers with the classes around it, to tell a wobble (1112221) from a
 *  handover (1112222222). */
function logCut({ kind, tMs }: BoundaryEvent, smoothed: number[], f: number): void {
  if (kind === 'silence→speaker' || kind === 'speaker→silence') return;
  const around = smoothed.slice(Math.max(0, f - 8), f + 9).join('');
  console.log(`[seg] ${kind} @${(tMs / 1000).toFixed(1)}s ${smoothed[f - 1]}→${smoothed[f]} ctx[${around}]`);
}
