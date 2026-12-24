/**
 * Builds the speech-to-text call a lane uses, from the invocation: which service, which model, and the live language
 * setting applied to every call.
 */
import { TranscriptionClient, confidenceFilterFromEnv, type SttPressure } from '@vexa/transcribe-whisper';
import { sttBackPressureFromEnv, sttBiasFromEnv, sttRequestTimingFromEnv, type Invocation, type Platform } from '../config/index.js';
import type { Transcribe } from './lane.js';
import { createLanguageControl, languageAwareTranscribe, type LanguageControl, type SttCall } from './language.js';

/** Google Meet delivers nothing for a speaker's silence, so a quiet microphone there can look like room
 *  noise to the lane's level gates; a voice found by its pitch is sent and its text kept as well. This is about the
 *  page's capture: an official source on Google Meet is judged like any other source. */
export const hearsQuietVoice = (platform: Platform | string): boolean => platform === 'google_meet';

/** The live language setting a lane runs with, seeded from invocation.v1. */
export function languageControlFrom(inv: Invocation): LanguageControl {
  return createLanguageControl({ language: inv.language, allowedLanguages: inv.allowedLanguages, task: inv.task });
}

/** Build the real STT transcribe closure from invocation.v1. The language is decided per call by
 *  the control (auto / forced / restricted), so the lane never knows about config.
 *  transcribeEnabled=false ⇒ a no-op transcribe (the engine still runs turn gating but emits empty
 *  text; recording-only meetings need no STT). `stt` replaces the TranscriptionClient call (tests);
 *  `env` supplies the BOT_STT_* settings; `maySend` is asked before every request, retries included. */
export function createTranscribe(
  inv: Invocation,
  control: LanguageControl = languageControlFrom(inv),
  stt?: SttCall,
  env: NodeJS.ProcessEnv = process.env,
  maySend?: () => boolean,
): Transcribe {
  if (inv.transcribeEnabled === false || !inv.transcriptionServiceUrl) {
    return async () => ({ text: '', language: inv.language ?? 'en', duration: 0, segments: [] });
  }
  if (stt) return languageAwareTranscribe(stt, control);
  const client = new TranscriptionClient({
    serviceUrl: inv.transcriptionServiceUrl,
    apiToken: inv.transcriptionServiceToken,
    model: inv.transcriptionModel ?? undefined,
    maySend,
    // the person's own Settings endpoint: every request held to the outbound URL guard
    publicOnly: inv.transcriptionServiceOwner === 'customer',
    // BOT_STT_TIMEOUT_SEC (forwarded by the runtime like the BOT_SPEAKER_* knobs); unset → 90 s.
    // The floor under it and what the audio and the upload add are hot settings.
    ...sttRequestTimingFromEnv(env),
    ...sttBackPressureFromEnv(env),
    // BOT_STT_CONFIDENCE_FILTER=strict (forwarded by the runtime); unset → the always-on rule only.
    confidenceFilter: confidenceFilterFromEnv(env.BOT_STT_CONFIDENCE_FILTER),
    // BOT_STT_HOTWORDS / BOT_STT_PROMPT (forwarded by the runtime): sent with every request to the
    // deployment's own backend.
    ...sttBiasFromEnv(env, inv.transcriptionServiceOwner),
    keepQuietVoice: !inv.source && hearsQuietVoice(inv.platform),
  });
  const transcribe: Transcribe & { sttPressure?: SttPressure } =
    languageAwareTranscribe((pcm, language, prompt, opts) => client.transcribe(pcm, language, prompt, opts), control);
  // The client's shared gate (one per bot): the per-channel lane reads it so it never sends a
  // window again while the client is backing off from an overloaded STT.
  transcribe.sttPressure = client.pressure();
  return transcribe;
}
