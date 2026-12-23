/**
 * Every setting of the buffer with its default, and the values one language may override.
 */

/** The window values one language may have of its own. */
export type WindowTuning = Partial<Pick<GmeetCompatibleBufferConfig, 'minAudioDuration' | 'submitInterval' | 'confirmThreshold' | 'maxBufferDuration' | 'idleTimeoutSec'>>;

export interface GmeetCompatibleBufferConfig {
  /** Window values per language (a code such as `en`); what a language does not name is the value below.
   *  They apply from the moment the language is known. Default: none, every language runs the same. */
  byLanguage?: Record<string, WindowTuning>;
  /** The language the meeting is set to, read live; undefined while it is detected. */
  language?: () => string | undefined;
  /** Minimum audio before it is submitted (seconds). */
  minAudioDuration?: number;
  /** Interval between submissions (seconds). */
  submitInterval?: number;
  /** Consecutive identical answers needed to confirm. */
  confirmThreshold?: number;
  /** Window length at which it is force-closed (seconds). */
  maxBufferDuration?: number;
  /** Seconds without audio after which the window is finalized and reset. */
  idleTimeoutSec?: number;
  sampleRate?: number;
  /** A window quieter than this (RMS) is not submitted: Whisper invents text over silence. The default
   *  is well under speech, so only true silence is held back. */
  silenceRmsThreshold?: number;
  /** After a prefix confirms, publish the rest of the answer as the new draft at once, instead of with
   *  the next answer. */
  publishTrailingDraftAfterPrefix?: boolean;
  /** Close the window when timestamped input jumps by more than two seconds. A caller that cuts turns
   *  itself turns this off, so that feeding audio never triggers a submission. */
  flushOnInputGap?: boolean;
  /** Run the submission timer. Replay turns it off and calls requestTranscription. */
  scheduleSubmissions?: boolean;
  /** The clock. Replay injects its own. */
  now?: () => number;
  logger?: (message: string) => void;
  /** The caller's filter for text Whisper is known to invent. Default: only empty text. */
  isHallucination?: (text: string) => boolean;
}

/** The config with every default filled in. */
export interface ResolvedConfig {
  tuning: Required<WindowTuning>;
  byLanguage: Map<string, Required<WindowTuning>>;
  language: (() => string | undefined) | undefined;
  sampleRate: number;
  silenceRmsThreshold: number;
  publishTrailingDraftAfterPrefix: boolean;
  flushOnInputGap: boolean;
  scheduleSubmissions: boolean;
  now: () => number;
  log: (message: string) => void;
  isHallucination: (text: string) => boolean;
}

export function resolveConfig(config: GmeetCompatibleBufferConfig = {}): ResolvedConfig {
  const tuning = {
    minAudioDuration: config.minAudioDuration ?? 2,
    submitInterval: config.submitInterval ?? 2,
    confirmThreshold: config.confirmThreshold ?? 2,
    maxBufferDuration: config.maxBufferDuration ?? 30,
    idleTimeoutSec: config.idleTimeoutSec ?? 15,
  };
  return {
    tuning,
    byLanguage: new Map(Object.entries(config.byLanguage ?? {}).map(([code, own]) => [code, { ...tuning, ...own }])),
    language: config.language,
    sampleRate: config.sampleRate ?? 16000,
    silenceRmsThreshold: config.silenceRmsThreshold ?? 0.0025,
    publishTrailingDraftAfterPrefix: config.publishTrailingDraftAfterPrefix ?? false,
    flushOnInputGap: config.flushOnInputGap ?? true,
    scheduleSubmissions: config.scheduleSubmissions ?? true,
    now: config.now ?? Date.now,
    log: config.logger ?? (() => undefined),
    isHallucination: config.isHallucination ?? ((text) => !text?.trim()),
  };
}

/**
 * The values a window runs with now: its language's, else everyone's.
 * The language is the meeting's setting, else the window's own last answer, else the last heard from anyone.
 */
export function tuningOf(config: ResolvedConfig, windowLanguage: string | undefined, heardLanguage: string | undefined): Required<WindowTuning> {
  if (!config.byLanguage.size) return config.tuning;
  const code = (config.language?.() ?? windowLanguage ?? heardLanguage ?? '').toLowerCase().split('-')[0];
  return config.byLanguage.get(code) ?? config.tuning;
}
