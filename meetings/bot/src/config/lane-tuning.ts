/**
 * The transcription lane's tuning, read from the environment.
 *
 * One pipeline by default: every window is shown at once as a draft, and a speaker's drafts are then
 * replaced by one segment transcribed again with context. An explicit `BOT_SPEAKER_*` knob always wins
 * over the profile. An invalid value is refused with a warning and the built-in default is used.
 */
import type { SpeakerStreamManagerConfig } from '@vexa/gmeet-pipeline';
import type { Invocation } from './config.js';

/** Every `BOT_SPEAKER_*` knob and the lane setting it sets. All are positive numbers;
 *  `confirmThreshold` must also be an integer. */
const SPEAKER_STREAM_ENV: Array<[Exclude<keyof SpeakerStreamManagerConfig, 'callbackStampedFrames' | 'maxHeldAudioSec'>, string]> = [
  ['minAudioDuration', 'BOT_SPEAKER_MIN_AUDIO_SEC'],
  ['submitInterval', 'BOT_SPEAKER_SUBMIT_INTERVAL_SEC'],
  ['confirmThreshold', 'BOT_SPEAKER_CONFIRM_THRESHOLD'],
  ['maxBufferDuration', 'BOT_SPEAKER_MAX_BUFFER_SEC'],
  ['idleTimeoutSec', 'BOT_SPEAKER_IDLE_TIMEOUT_SEC'],
  ['minFinalAudioSec', 'BOT_SPEAKER_MIN_FINAL_AUDIO_SEC'],
  ['pauseFinalMs', 'BOT_SPEAKER_PAUSE_FINAL_MS'],
];

/** Per-request STT timeout (ms) from `BOT_STT_TIMEOUT_SEC`, or undefined for the client default
 *  (90 s). A value under 20 s is refused loudly: a remote realtime STT answers a few seconds of
 *  audio in 5–30 s, and a shorter timeout aborts requests that would have answered. */
export function sttTimeoutMsFromEnv(
  env: NodeJS.ProcessEnv = process.env,
  warn: (message: string) => void = (message) => console.warn(`[bot] ${message}`),
): number | undefined {
  const raw = env.BOT_STT_TIMEOUT_SEC;
  if (raw === undefined || raw.trim() === '') return undefined;
  const value = Number(raw);
  if (!Number.isFinite(value) || value < 20) {
    warn(`BOT_STT_TIMEOUT_SEC=${JSON.stringify(raw)} is invalid (must be a number of seconds >= 20); using the built-in 90 s`);
    return undefined;
  }
  return Math.round(value * 1000);
}

type NumberSetting = [variable: string, fallback: number];

/** A positive number from the environment; blank, broken or not positive → the fallback. */
function positiveFromEnv(env: NodeJS.ProcessEnv, [variable, fallback]: NumberSetting): number {
  const value = Number((env[variable] ?? '').trim());
  return Number.isFinite(value) && value > 0 ? value : fallback;
}

/** Two values of which the first may not exceed the second. In the wrong order both are the fallbacks. */
export function orderedPairFromEnv(
  env: NodeJS.ProcessEnv, low: NumberSetting, high: NumberSetting,
  warn: (message: string) => void = (message) => console.warn(`[bot] ${message}`),
): [number, number] {
  const pair: [number, number] = [positiveFromEnv(env, low), positiveFromEnv(env, high)];
  if (pair[0] <= pair[1]) return pair;
  warn(`${low[0]}=${pair[0]} is above ${high[0]}=${pair[1]}; using the built-in ${low[1]} and ${high[1]}`);
  return [low[1], high[1]];
}

/** How one speech request's timeout is sized: its floor and ceiling, and what its audio and its upload add.
 *  A ceiling set alone stays the ceiling, also under the built-in floor. A floor set above the ceiling is the
 *  wrong order: both are then the built-in ones. */
export function sttRequestTimingFromEnv(
  env: NodeJS.ProcessEnv = process.env,
  warn: (message: string) => void = (message) => console.warn(`[bot] ${message}`),
): { requestTimeoutMs?: number; minRequestTimeoutMs: number; timeoutPerAudioSec: number; minUploadBytesPerSec: number } {
  const sized = {
    timeoutPerAudioSec: positiveFromEnv(env, ['BOT_STT_TIMEOUT_PER_AUDIO_SEC', 3]),
    minUploadBytesPerSec: positiveFromEnv(env, ['BOT_STT_MIN_UPLOAD_BYTES_PER_SEC', 16_384]),
  };
  const requestTimeoutMs = sttTimeoutMsFromEnv(env, warn);
  const minRequestTimeoutMs = positiveFromEnv(env, ['BOT_STT_MIN_TIMEOUT_MS', 30_000]);
  if (env.BOT_STT_MIN_TIMEOUT_MS && minRequestTimeoutMs > (requestTimeoutMs ?? 90_000)) {
    warn(`BOT_STT_MIN_TIMEOUT_MS=${minRequestTimeoutMs} is above the request timeout ${requestTimeoutMs ?? 90_000} ms; using the built-in 30000 and 90000`);
    return { ...sized, minRequestTimeoutMs: 30_000 };
  }
  return { ...sized, requestTimeoutMs, minRequestTimeoutMs };
}

/** How the bot holds back from an overloaded speech service that names no wait of its own: the first and the
 *  longest pause, and how many overload answers in a row leave a single request to try whether it is back. */
export function sttBackPressureFromEnv(
  env: NodeJS.ProcessEnv = process.env,
  warn: (message: string) => void = (message) => console.warn(`[bot] ${message}`),
): { breakerThreshold: number; overloadBackoffBaseMs: number; overloadBackoffMaxMs: number } {
  const [overloadBackoffBaseMs, overloadBackoffMaxMs] = orderedPairFromEnv(
    env, ['BOT_STT_OVERLOAD_PAUSE_BASE_MS', 2000], ['BOT_STT_OVERLOAD_PAUSE_MAX_MS', 30_000], warn);
  return { breakerThreshold: Math.ceil(positiveFromEnv(env, ['BOT_STT_BREAKER_THRESHOLD', 3])), overloadBackoffBaseMs, overloadBackoffMaxMs };
}

/** Show fast, then reconfirm: every window is shown at once as a draft, and each speaker's drafts are
 *  replaced by ONE segment transcribed again with context when the speaker pauses or this many
 *  seconds accumulate. BOT_TRANSCRIPT_RECONFIRM_SEC (forwarded by the runtime); unset → 10; 0 → off. */
export const DEFAULT_RECONFIRM_SEC = 10;
export function reconfirmSecFromEnv(env: NodeJS.ProcessEnv = process.env): number {
  const raw = (env.BOT_TRANSCRIPT_RECONFIRM_SEC ?? '').trim();
  if (raw === '') return DEFAULT_RECONFIRM_SEC;
  const v = Number(raw);
  return Number.isFinite(v) && v >= 0 ? Math.min(v, 30) : DEFAULT_RECONFIRM_SEC;
}

/** What every transcription request is biased with: `BOT_STT_HOTWORDS` (names and domain words the
 *  model should prefer, e.g. "Robin, review queue, pull request") and `BOT_STT_PROMPT` (a fixed
 *  opening for the request's prompt). Unset → nothing is sent. Nor is it to a person's own endpoint
 *  (`owner` 'customer'): these are the deployment's words, and a backend that does not know
 *  `hotwords` may refuse every request that carries it. */
export function sttBiasFromEnv(env: NodeJS.ProcessEnv = process.env, owner?: Invocation['transcriptionServiceOwner']): { hotwords?: string; initialPrompt?: string } {
  if (owner === 'customer') return {};
  const hotwords = (env.BOT_STT_HOTWORDS ?? '').trim();
  const initialPrompt = (env.BOT_STT_PROMPT ?? '').trim();
  return { ...(hotwords ? { hotwords } : {}), ...(initialPrompt ? { initialPrompt } : {}) };
}

/** How often a speaker's detected language is tested again (per-channel lane, auto-detection).
 *  BOT_LANGUAGE_RECHECK_SEC (forwarded by the runtime); unset or 0 → never; at least 10. */
export function languageRecheckMsFromEnv(env: NodeJS.ProcessEnv = process.env): number {
  const v = Number((env.BOT_LANGUAGE_RECHECK_SEC ?? '').trim());
  return Number.isFinite(v) && v > 0 ? Math.max(v, 10) * 1000 : 0;
}

/** The lane tuning. ONE pipeline by default — show fast, then reconfirm: a pause of 500–700 ms ends
 *  an utterance and sends it once, one answer confirms it as a DRAFT shown at once, windows stay
 *  under 10 s, and per-participant tracks pipeline a fresh draft about every second; the drafts are
 *  then replaced by one reconfirmed segment (pipeline.ts, BOT_TRANSCRIPT_RECONFIRM_SEC). Measured on
 *  the guarantee harness against 0.12 (3 speakers, real STT): visible p95 0.1 s vs 0.7 s, confirmed
 *  p95 3.5 s vs 3.2 s, coverage 0.946 vs 0.935. Without reconfirmation the same tuning publishes its
 *  first versions as final (coverage 0.914, short fragments), so it is used only with it — or when
 *  `BOT_TRANSCRIPTION_LATENCY=low` asks for it explicitly. `BOT_TRANSCRIPTION_LATENCY=standard` keeps
 *  the built-in confirm-on-agreement lane. A voice note's microphone streams continuously and
 *  pipelined drafts starve there, so it takes the tuning without them. Explicit BOT_SPEAKER_* knobs
 *  still win. */
export function withLatencyProfile(
  platform: string,
  config: SpeakerStreamManagerConfig | undefined,
  env: NodeJS.ProcessEnv = process.env,
): SpeakerStreamManagerConfig | undefined {
  const mode = (env.BOT_TRANSCRIPTION_LATENCY ?? '').trim().toLowerCase();
  const fast = mode === 'low' || (mode !== 'standard' && reconfirmSecFromEnv(env) > 0);
  if (!fast) return config;
  const base: SpeakerStreamManagerConfig = platform === 'voice_note'
    ? { pauseFinalMs: 700, idleTimeoutSec: 1, submitInterval: 1, maxBufferDuration: 10, confirmThreshold: 1 }
    : { pauseFinalMs: 500, idleTimeoutSec: 1, submitInterval: 1, maxBufferDuration: 10, confirmThreshold: 1,
        pipelineDrafts: true, minAudioDuration: 0.75 };
  return { ...base, ...(config ?? {}) };
}

/** The per-channel lane's tuning: this launch's, and what each language has of its own (hot/env.ts). */
export function speakerLaneConfig(
  platform: string,
  env: NodeJS.ProcessEnv = process.env,
  envByLanguage: Record<string, Record<string, string>> = {},
): SpeakerStreamManagerConfig | undefined {
  const config = withLatencyProfile(platform, speakerStreamConfigFromEnv(env), env);
  const byLanguage = Object.fromEntries(Object.entries(envByLanguage)
    .map(([code, own]) => [code, speakerStreamConfigFromEnv(own)] as const).filter(([, c]) => c !== undefined));
  return Object.keys(byLanguage).length ? { ...config, byLanguage } as SpeakerStreamManagerConfig : config;
}

/** Read optional Meet speaker-stream tuning knobs from the bot environment. */
export function speakerStreamConfigFromEnv(
  env: NodeJS.ProcessEnv = process.env,
  warn: (message: string) => void = (message) => console.warn(`[bot] ${message}`),
): SpeakerStreamManagerConfig | undefined {
  const config: SpeakerStreamManagerConfig = {};
  let configured = false;
  for (const [property, key] of SPEAKER_STREAM_ENV) {
    const raw = env[key];
    if (raw === undefined || raw.trim() === '') continue;
    const value = Number(raw);
    const valid = Number.isFinite(value) && value > 0 &&
      (property !== 'confirmThreshold' || Number.isInteger(value));
    if (!valid) {
      warn(`${key}=${JSON.stringify(raw)} is invalid; using the built-in speaker-stream default`);
      continue;
    }
    (config as Record<string, number>)[property] = value;   // every env-tunable knob is numeric
    configured = true;
  }
  return configured ? config : undefined;
}
