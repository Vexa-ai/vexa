/**
 * The speech-to-text a replay runs against: the real client when a service is named, else a stub.
 * The bearer token comes from VEXA_STT_TOKEN, never from the command line.
 */
import { TranscriptionClient, type TranscriptionResult } from '@vexa/transcribe-whisper';

const SAMPLE_RATE = 16_000;

export interface ReplayStt {
  transcribe(pcm: Float32Array, prompt?: string): Promise<TranscriptionResult>;
  /** Requests made, how many failed, and the audio sent (ms). */
  readonly used: { calls: number; failures: number; audioMs: number };
  readonly real: boolean;
}

/** `stubWord` names the i-th second of a window for the stub. A failed request is counted and answered with
 *  no text, as the service itself would answer silence. */
export function sttFor(
  opts: { url?: string; model?: string; language?: string }, stubWord: (pcm: Float32Array, second: number) => string,
): ReplayStt {
  const used = { calls: 0, failures: 0, audioMs: 0 };
  const { url, model, language } = opts;
  const client = url ? new TranscriptionClient({ serviceUrl: url, apiToken: process.env.VEXA_STT_TOKEN, model }) : null;
  return {
    used,
    real: client !== null,
    async transcribe(pcm, prompt) {
      const duration = pcm.length / SAMPLE_RATE;
      used.calls++;
      used.audioMs += duration * 1000;
      if (!client) {
        const text = Array.from({ length: Math.max(1, Math.floor(duration)) }, (_, second) => stubWord(pcm, second)).join(' ');
        return {
          text, language: language ?? 'en', language_probability: 0.99, duration,
          segments: [{ text, start: 0, end: duration, no_speech_prob: 0.01, avg_logprob: -0.2, compression_ratio: 1.1 } as any],
        };
      }
      try {
        return await client.transcribe(pcm, language, prompt);
      } catch {
        used.failures++;
        return { text: '', language: language ?? 'en', duration, segments: [] };
      }
    },
  };
}
