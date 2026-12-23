/**
 * Screen recording — the meeting as the bot's display shows it, with its sound, as live HLS.
 *
 * Off unless the deployment sets RECORD_VIDEO; then every meeting that is recorded also gets its
 * picture. It runs beside the audio recording (recording.ts), which stays as it is and creates the
 * recording this one adds to. Best-effort: a fault here never changes how the bot joins or leaves.
 *
 * Needs ffmpeg, the X display and the `record_sink` PulseAudio sink that the bot's entrypoint adds
 * when RECORD_VIDEO is on, so what it captures is proven only in the bot image.
 */
import * as fs from 'fs';
import { RecordingService, RecordingCaptureService } from '@vexa/recording';
import type { Invocation } from '../config/config.js';

/** The deployment turned video on, and this meeting is recorded. */
export function wantsVideoCapture(inv: Invocation, env: NodeJS.ProcessEnv = process.env): boolean {
  const on = ['1', 'true', 'yes', 'on'].includes((env.RECORD_VIDEO ?? '').trim().toLowerCase());
  return on && !!inv.recordingEnabled && !!inv.captureModes?.includes('video');
}

/** The part of RecordingCaptureService this uses; tests give a fake. */
export interface Capture {
  start(): void;
  stop(): Promise<void>;
  cleanup(): Promise<void>;
  getStartTime(): number;
  getPlaylistPath(): string;
}

export interface VideoRecordingDeps {
  capture?: (onFile: (name: string, absPath: string) => void) => Capture;
  upload?: (data: Buffer, name: string, isFinal: boolean, startedAtMs: number) => Promise<void>;
  log: (m: string) => void;
  retryDelayMs?: number;
}

const ATTEMPTS = 6;
/** How long a leaving bot goes on sending what is left. */
const STOP_MS = 60_000;

/** Stops the audio, then the picture, which is stopped even when stopping the audio fails. */
export async function stopBoth(stopAudio: () => Promise<void>, stopVideo?: () => Promise<void>): Promise<void> {
  try { await stopAudio(); } finally { await stopVideo?.(); }
}

/** Start recording the screen. Returns the stop, which sends what is left; calling it again does nothing. */
export function startVideoRecording(inv: Invocation, deps: VideoRecordingDeps): () => Promise<void> {
  const { log } = deps;
  const url = inv.recordingUploadUrl?.replace(/\/upload$/, '/hls');
  if (!deps.upload && !url) { log('video: no recording upload address, not recording'); return async () => {}; }
  const service = new RecordingService(inv.meeting_id ?? 0, inv.connectionId ?? '');
  const upload = deps.upload ?? ((data, name, isFinal, startedAtMs) =>
    service.uploadHlsFile(url!, inv.token ?? '', data, name, isFinal, startedAtMs));

  let giveUpAt = Infinity;
  let queue: Promise<void> = Promise.resolve();
  // In order, one at a time. The first files wait for the audio's first chunk, which creates the
  // recording; until then the server answers 409, hence the retries.
  const send = (capture: Capture, name: string, absPath: string, isFinal = false): void => {
    queue = queue.then(async () => {
      if (Date.now() > giveUpAt) return;
      for (let attempt = 1; ; attempt++) {
        try {
          await upload(await fs.promises.readFile(absPath), name, isFinal, capture.getStartTime());
          if (name.endsWith('.m4s')) await fs.promises.unlink(absPath);   // the disk holds only what is not sent
          return;
        } catch (e) {
          if (attempt >= (giveUpAt < Infinity ? 2 : ATTEMPTS)) { log(`video: ${name} not uploaded: ${String(e)}`); return; }
          await new Promise((r) => setTimeout(r, deps.retryDelayMs ?? 5_000));
        }
      }
    });
  };

  const make = deps.capture ?? ((onFile) => new RecordingCaptureService({ onFile }));
  const capture: Capture = make((name, absPath) => send(capture, name, absPath));
  try {
    capture.start();
  } catch (e) {
    void capture.cleanup();
    throw e;
  }
  log('video: recording the screen');

  let stopped: Promise<void> | null = null;
  return () => {
    stopped ??= (async () => {
      giveUpAt = Date.now() + STOP_MS;
      await capture.stop();
      send(capture, 'playlist.m3u8', capture.getPlaylistPath(), true);
      await queue;
      await capture.cleanup();
    })();
    return stopped;
  };
}
