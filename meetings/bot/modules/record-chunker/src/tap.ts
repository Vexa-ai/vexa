/**
 * The recording tap a host starts: it records a given stream, or the audio of the whole page.
 * The same tap serves every platform that plays the meeting's audio in the page, in the bot and in the
 * browser extension.
 */
import { MediaRecorderChunker } from "./chunker.js";
import { PageRecording } from "./page-recording.js";
import type { RecordingTap, RecordingTapOptions } from "./types.js";

export interface CreateRecordingTapOptions extends RecordingTapOptions {
  /** A ready stream to record as it is. Without it, every audio element on the page is mixed and the mix
   *  is recorded and supervised (see page-recording.ts). */
  stream?: MediaStream;
  /** How often the page is scanned for audio, in ms. Default 2000. */
  scanIntervalMs?: number;
}

export function createRecordingTap(opts: CreateRecordingTapOptions): RecordingTap {
  // A recording has one second 0, however often its recorder is restarted.
  let announced = false;
  const onStarted = () => {
    if (announced) return;
    announced = true;
    opts.onStarted?.();
  };
  return opts.stream ? streamTap({ ...opts, stream: opts.stream, onStarted }) : new PageRecording({ ...opts, onStarted });
}

function streamTap(opts: RecordingTapOptions & { stream: MediaStream }): RecordingTap {
  let chunker: MediaRecorderChunker | null = null;
  return {
    async start(): Promise<void> {
      if (chunker) return;
      chunker = new MediaRecorderChunker(opts);
      await chunker.start();
    },
    async stop(): Promise<void> {
      if (chunker?.getMediaRecorder()?.state === "recording") await chunker.stop();
      chunker = null;
    },
  };
}
