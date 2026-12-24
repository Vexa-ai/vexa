/**
 * Every number the mixed lane is tuned by, read from the environment once, when a lane starts. The lane's
 * parts are given a `LaneSettings`; none of them reads `process.env`.
 */

/** Setting: [environment variable, default]. */
export const SETTING_TABLE = {
  /** A span quieter than this (RMS) never goes to speech-to-text. */
  dropRms: ['VEXA_DROP_RMS', 0.006],
  /** Longest time a turn's audio may stay unconfirmed. Past it the turn rolls into a new one, so a window
   *  always fits speech-to-text's input. */
  turnMaxMs: ['VEXA_TURN_MAX_MS', 28_000],
  /** A turn on a track with a draft rolls after this much unconfirmed audio, so the first final text of a
   *  monologue does not wait for a pause (about 9 s in a live meeting). */
  provisionalCutMs: ['VEXA_PROVISIONAL_CUT_MS', 4000],
  /** The segmentation model ends speech slightly early. After speaker → silence, this much more audio goes to
   *  speech-to-text so the last word survives; published times still stop at the end of the turn. */
  silenceCloseContextMs: ['VEXA_SILENCE_CLOSE_CONTEXT_MS', 350],
  /** A draft with no new text for this long is committed. Longer than a pause inside a sentence. */
  confirmTtlMs: ['VEXA_CONFIRM_TTL_MS', 2500],
  /** Shortest unconfirmed window worth a call while the turn is open. */
  minSubmitMs: ['VEXA_MIN_SUBMIT_MS', 800],
  /** How often the open turn is sent again. */
  submitTickMs: ['VEXA_SUBMIT_TICK_MS', 2000],
  /** The gap before a turn goes with it when it carries energy and is this long: a shorter one is boundary
   *  jitter, a longer one a real pause. */
  gapReclaimMinMs: ['VEXA_GAP_RECLAIM_MIN_MS', 400],
  gapReclaimMaxMs: ['VEXA_GAP_RECLAIM_MAX_MS', 10_000],
  /** This much audible audio with no turn open, and the lane opens one itself. As long as the first turn may
   *  be extended back, so a working segmenter always answers sooner. */
  missedOpenMs: ['VEXA_MISSED_OPEN_MS', 12_000],
  /** In 'auto', how much audio the transport gets to report something before it is ignored for good. */
  turnSourceGraceMs: ['VEXA_TURN_SOURCE_GRACE_MS', 20_000],
  /** A hint never cuts a turn younger than this. A longer minimum halves the cuts and doubles the rows left
   *  under the previous speaker: the segmenter does not reliably cut where the speaker changes. */
  hintCutMinTurnMs: ['VEXA_HINT_CUT_MIN_TURN_MS', 300],
  /** A tile lights after speech starts, so a new hint may claim an unnamed turn that ended this recently. Wider
   *  than the hint namer's own tolerance, short enough not to reach an older speaker's turn. */
  claimWindowMs: ['VEXA_CLAIM_WINDOW_MS', 8000],
  /** Share of the lit time over a turn that one name needs for such a claim. */
  claimMinShare: ['VEXA_CLAIM_MIN_SHARE', 0.6],
  /** Confidence a different name needs, over the open turn's whole window, to take a turn already named. An
   *  absolute bar: the first name's confidence was measured on a much shorter window and does not compare. */
  reattributeMinConfidence: ['VEXA_REATTRIBUTE_MIN_CONFIDENCE', 0.75],
  /** A turn this short by a new name, this soon after another speaker, stays unnamed: a tile that flips
   *  briefly is more often an echo than a speaker. */
  shortUiSwitchMaxMs: ['VEXA_SHORT_UI_SWITCH_MAX_MS', 3200],
  shortUiSwitchGapMs: ['VEXA_SHORT_UI_SWITCH_GAP_MS', 2500],
  /** Tile events this close to a contested instant count for it. A speaker's tile is asserted again about every
   *  two seconds. */
  contestedHintToleranceMs: ['VEXA_CONTESTED_HINT_TOLERANCE_MS', 1000],
  /** Tile events a participant needs in the whole meeting before tiles count for or against them. */
  contestedMinTileEvidence: ['VEXA_CONTESTED_MIN_TILE_EVIDENCE', 3],
  /** An unowned span that starts this soon after a turn may be that turn's track. */
  orphanAdjacentMs: ['VEXA_ORPHAN_ADJACENT_MS', 1500],
  /** How far a hint arrives behind the speech it names. */
  hintCutLagMs: ['VEXA_HINT_CUT_LAG_MS', 250],
  /** Where the hint is the server's verdict, a turn this short that is still unnamed when it closes takes the name lit
   *  longest over it. */
  fragmentMaxMs: ['VEXA_FRAGMENT_MAX_MS', 1500],
  /** The first turn starts at the first audio frame when its boundary comes within this of it: the segmenter
   *  needs seconds to lock on, and the speech before that is already in the ring. */
  firstTurnReachMs: ['VEXA_FIRST_TURN_REACH_MS', 12_000],
  /** Confirmed text sent along as the next call's prompt (characters). */
  promptTailChars: ['VEXA_PROMPT_TAIL_CHARS', 200],
  /** A silence this long clears the prompt, so invented text cannot feed itself. */
  silencePromptResetMs: ['VEXA_SILENCE_PROMPT_RESET_MS', 3000],
  /** New audio an open turn needs since its last pass: the same window returns the same text. */
  minNewAudioMs: ['VEXA_MIN_NEW_AUDIO_MS', 500],
  /** Only a window that starts this soon after the confirmed audio can repeat it. */
  repeatReachMs: ['VEXA_REPEAT_REACH_MS', 4000],
  /** Confirmed text remembered to recognise a repeat (characters). */
  tailDedupChars: ['VEXA_TAIL_DEDUP_CHARS', 120],
  /** Below this probability of its own language guess, a result is not trusted. */
  minLanguageProbability: ['VEXA_MIN_LANGUAGE_PROBABILITY', 0.3],
} as const;

export type LaneSettings = { readonly [K in keyof typeof SETTING_TABLE]: number } & {
  /** VEXA_TRACE_SPANS: log every window sent to speech-to-text, and every one withheld. */
  readonly traceSpans: boolean;
  /** VEXA_HF_CACHE: the folder in the image that holds the segmentation model. */
  readonly modelCacheDir?: string;
};

export function readLaneSettings(env: Record<string, string | undefined> = process.env): LaneSettings {
  const numbers = Object.fromEntries(Object.entries(SETTING_TABLE).map(([name, [variable, fallback]]) =>
    [name, Number(env[variable] || fallback)])) as Record<keyof typeof SETTING_TABLE, number>;
  return { ...numbers, traceSpans: !!env.VEXA_TRACE_SPANS, modelCacheDir: env.VEXA_HF_CACHE || undefined };
}

// ── Fixed by the lane's design ──────────────────────────────────────────────

export const SAMPLE_RATE = 16000;
/** Audio kept: a full unconfirmed window plus the segmenter's lag. */
export const RING_MS = 120_000;
/** Closed turns without a name that are kept for a later hint. */
export const MAX_UNRESOLVED = 100;
/** The name of text nobody can be named for. */
export const PROVISIONAL_SPEAKER = 'Speaker';
