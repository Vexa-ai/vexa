/**
 * Records every transcribe request and its answer (or its typed fault) as one line in
 * `<session>.stt.jsonl`.
 *
 * This is what lets a replay tell "the audio reached the speech service and came back empty" from
 * "the audio never got there". A write fault never disturbs transcription.
 */
import { appendFile } from 'node:fs/promises';
import { sttTapePath } from './parts.js';

/** The shape of the transcribe call being wrapped. */
type TranscribeFn = (pcm: Float32Array, prompt?: string) => Promise<{
  text: string; language: string; duration: number; segments: unknown[];
}>;

/** One line of the file. `ok: false` lines carry `kind`, `status`, `error` instead of the answer. */
export interface SttTapRecord {
  at: string; ms: number; pcm_len: number; prompt_len: number; ok: boolean;
  text?: string; language?: string; duration?: number; segments?: number;
  kind?: string; status?: number; error?: string;
}

/** Return `transcribe` unchanged in behaviour, with each round trip written beside the tape. */
export function wrapTranscribeWithTap<T extends TranscribeFn>(
  transcribe: T,
  sessionPath: string,
  log: (m: string) => void = (m) => console.log(`[bot] stt-tap: ${m}`),
): T {
  const path = sttTapePath(sessionPath);
  let faults = 0;
  const write = (rec: SttTapRecord): void => {
    appendFile(path, JSON.stringify(rec) + '\n', 'utf8')
      .catch((e) => { if (faults++ < 5) log(`write failed: ${String(e)}`); });
  };
  const tapped = (async (pcm: Float32Array, prompt?: string, hint?: { language?: string }) => {
    const t0 = Date.now();
    try {
      const res = await (transcribe as unknown as (p: Float32Array, q?: string, h?: { language?: string }) => Promise<Awaited<ReturnType<T>>>)(pcm, prompt, hint);
      write({ at: new Date(t0).toISOString(), ms: Date.now() - t0, pcm_len: pcm.length, prompt_len: prompt?.length ?? 0, ok: true, text: res.text, language: res.language, duration: res.duration, segments: res.segments.length });
      return res;
    } catch (e) {
      const x = e as { kind?: string; status?: number; message?: string };
      write({ at: new Date(t0).toISOString(), ms: Date.now() - t0, pcm_len: pcm.length, prompt_len: prompt?.length ?? 0, ok: false, kind: x?.kind ?? 'unknown', status: x?.status, error: x?.message });
      throw e;
    }
  }) as unknown as T;
  return tapped;
}
