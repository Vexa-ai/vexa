/**
 * Recording chunks from the meeting page to the recording sink.
 */
import { randomUUID } from 'node:crypto';
import type { Page } from '@vexa/remote-browser';
import type { RecordingMasterFormat } from '@vexa/recording';
import type { Invocation } from '../config/index.js';
import { recordingTimesliceMs, type BotRecordingSink, type ChunkInfo } from '../recording/chunk-sink.js';
import { meetingFrame } from './meeting-frame.js';

/** Sent by the bot's recorder with each chunk. One for the process: the exposed function outlives a reload
 *  of the page. */
const RECORDER_KEY = randomUUID();

/**
 * Start the page-side recording tap → recording.v1 chunks → the BotRecordingSink.  // L4 (VM).
 *
 * The MediaRecorder loop lives in @vexa/record-chunker (bundled into window.VexaBrowserUtils, like
 * the capture bricks). It records the meeting's combined audio mix, base64-encodes each timeslice,
 * and hands it to `onChunk`. We bridge those chunks over the Playwright boundary to `recording.chunk`
 * using the SAME key the orchestrator closes with (`platform/native`); the sink uploads each chunk to
 * meeting-api the moment it arrives (#491/#412 — every finished part is durable before the meeting
 * ends), and the master is assembled server-side on read. The trailing empty is_final chunk (on
 * stop) is the COMPLETED signal. Started post-admission (on the live meeting page, where the
 * participant <audio> elements exist), exactly like the capture bridge.
 */
export async function startRecording(page: Page, inv: Invocation, recording: BotRecordingSink): Promise<() => Promise<void>> {
  const key = `${inv.platform}/${inv.nativeMeetingId ?? inv.connectionId ?? 'session'}`;
  const target = await meetingFrame(page, inv);
  // Recording part interval (ms): the MediaRecorder timeslice = the durable-upload granularity.
  // Env-overridable (VEXA_RECORDING_TIMESLICE_MS) so a live multi-part run can shrink it to land
  // ≥2 parts in a short meeting (#509 A5); default 15000 (production parity). Each timeslice is a
  // chunk uploaded the moment it is produced (recording/chunk-sink.ts sink), so a SIGKILL leaves every
  // finished part durable (#412). Invalid / non-positive values fall back to the default.
  const timesliceMs = recordingTimesliceMs();
  // Node-side: decode one base64 recording.v1 chunk → the per-chunk upload sink. mimeType→format.
  let otherSeen = false;
  await page.exposeFunction('__vexaRecordingChunk', (recorderKey: string, base64: string, chunkSeq: number, isFinal: boolean, mimeType: string, startedAtMs?: number, info?: ChunkInfo): void => {
    if (recorderKey !== RECORDER_KEY) {
      if (!otherSeen) console.log('[bot] recording: a chunk without the recorder\'s key was not taken');
      otherSeen = true;
      return;
    }
    const bytes = base64 ? new Uint8Array(Buffer.from(base64, 'base64')) : new Uint8Array(0);
    const format: RecordingMasterFormat = /wav/i.test(mimeType) ? 'wav' : 'webm';
    recording.chunk(key, chunkSeq, isFinal, format, bytes, startedAtMs, info);
  }).catch((e: Error) => { if (!String(e.message).includes('already registered')) throw e; });

  // Page-side: start the generic recording tap (finds + combines the page audio elements) — in the
  // frame the participants' <audio> lives in.
  await target.evaluate(async ({ timesliceMs, recorderKey }) => {
    const w = (globalThis as any) as Record<string, any>;
    if (w.VexaBrowserUtils?.createRecordingTap && !w.__vexaRecordingTap) {
      let recordingStartedAtMs: number | undefined;
      w.__vexaRecordingTap = w.VexaBrowserUtils.createRecordingTap({
        onStarted: () => { recordingStartedAtMs = Date.now(); },
        timesliceMs,
        onChunk: async (c: { base64: string; chunkSeq: number; isFinal: boolean; mimeType: string } & ChunkInfo) => {
          try { await w.__vexaRecordingChunk(recorderKey, c.base64, c.chunkSeq, c.isFinal, c.mimeType, recordingStartedAtMs, { part: c.part, stopped: c.stopped }); return true; }
          catch { return false; }
        },
      });
      await w.__vexaRecordingTap.start();
    }
  }, { timesliceMs, recorderKey: RECORDER_KEY }).catch((e) => {
    recording.startFailed(e);
    console.error(`[bot] recording bridge: page-side start failed: ${String(e)}`);
  });

  // Stop fn: stop the recorder so it flushes the final (isFinal) chunk → master assembly.
  return async () => {
    await target.evaluate(async () => {
      const w = (globalThis as any) as Record<string, any>;
      try { await w.__vexaRecordingTap?.stop?.(); } catch { /* best-effort */ }
    }).catch(() => { /* page already gone */ });
  };
}
