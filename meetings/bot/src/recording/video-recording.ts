/**
 * Screen recording — the meeting as the bot's display shows it, with its sound, as live HLS.
 *
 * Off unless the deployment sets RECORD_VIDEO; then every meeting that is recorded also gets its
 * picture. It runs beside the audio recording (chunk-sink.ts), which stays as it is and creates the
 * recording this one adds to. Best-effort: a fault here never changes how the bot joins or leaves.
 *
 * Needs ffmpeg, the X display and the `record_sink` PulseAudio sink that the bot's entrypoint adds
 * when RECORD_VIDEO is on, so what it captures is proven only in the bot image.
 */
import * as fs from 'fs';
import { RecordingService, RecordingCaptureService } from '@vexa/recording';
import type { Invocation } from '../config/index.js';

/** The deployment turned video on, and this meeting is recorded. */
export function wantsVideoCapture(inv: Invocation, env: NodeJS.ProcessEnv = process.env): boolean {
  const on = ['1', 'true', 'yes', 'on'].includes((env.RECORD_VIDEO ?? '').trim().toLowerCase());
  return on && !!inv.recordingEnabled && !!inv.captureModes?.includes('video');
}

/** The part of RecordingCaptureService this uses; tests give a fake. */
export interface Capture {
  start(): void;
  stop(): Promise<void>;
  /** End at once, without the segment under way. */
  discard(): Promise<void>;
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

export interface VideoRecording {
  /** Stop and send what is left. Calling it again does nothing. */
  stop(): Promise<void>;
  /** Somebody refused: end at once. The segment under way and every one not sent yet are thrown away, and the
   *  playlist is closed over those the server has. Also ends a `stop` that is still sending. */
  discard(): Promise<void>;
}

/** The playlist with only the segments in `sent`; closed unless `closed` is false. */
export function playlistOf(text: string, sent: ReadonlySet<string>, closed = true): string {
  const out: string[] = [];
  let entry: string[] = [];            // the tags that belong to the next segment
  for (const line of text.split(/\r?\n/)) {
    if (line.startsWith('#EXTINF')) entry = [line];
    else if (/^chunk-\d+\.m4s$/.test(line)) { if (sent.has(line)) out.push(...entry, line); entry = []; }
    else if (line && line !== '#EXT-X-ENDLIST') (entry.length ? entry : out).push(line);
  }
  return [...out, ...(closed ? ['#EXT-X-ENDLIST'] : []), ''].join('\n');
}

/** Start recording the screen. */
export function startVideoRecording(inv: Invocation, deps: VideoRecordingDeps): VideoRecording {
  const { log } = deps;
  const url = inv.recordingUploadUrl?.replace(/\/upload$/, '/hls');
  if (!deps.upload && !url) { log('video: no recording upload address, not recording'); return { stop: async () => {}, discard: async () => {} }; }
  const service = new RecordingService(inv.meeting_id ?? 0, inv.connectionId ?? '');
  const upload = deps.upload ?? ((data, name, isFinal, startedAtMs) =>
    service.uploadHlsFile(url!, inv.token ?? '', data, name, isFinal, startedAtMs));

  let giveUpAt = Infinity;
  let discarded: Promise<void> | null = null;
  const sent = new Set<string>();
  let queue: Promise<void> = Promise.resolve();
  // In order, one at a time. The first files wait for the audio's first chunk, which creates the
  // recording; until then the server answers 409, hence the retries.
  const send = (capture: Capture, name: string, absPath: string, isFinal = false): void => {
    queue = queue.then(async () => {
      if (Date.now() > giveUpAt) return;
      for (let attempt = 1; ; attempt++) {
        try {
          const file = await fs.promises.readFile(absPath);
          // A playlist names only the segments the server has: one that was given up is not listed.
          const data = name === 'playlist.m3u8'
            ? Buffer.from(playlistOf(file.toString('utf8'), sent, isFinal || file.includes('#EXT-X-ENDLIST')))
            : file;
          if (discarded) return;
          await upload(data, name, isFinal, capture.getStartTime());
          sent.add(name);
          if (name.endsWith('.m4s')) await fs.promises.unlink(absPath);   // the disk holds only what is not sent
          return;
        } catch (e) {
          if (discarded) return;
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
  const discard = async (): Promise<void> => {
    await capture.discard();
    await queue;                       // at most the one upload under way, of a segment finished before
    try {
      const playlist = await fs.promises.readFile(capture.getPlaylistPath(), 'utf8').catch(() => '');
      if (sent.has('init.mp4') && playlist) {
        await upload(Buffer.from(playlistOf(playlist, sent)), 'playlist.m3u8', true, capture.getStartTime());
      }
    } catch (e) {
      log(`video: the playlist was not closed: ${String(e)}`);
    } finally {
      await capture.cleanup();
    }
  };
  return {
    stop() {
      stopped ??= discarded ?? (async () => {
        giveUpAt = Date.now() + STOP_MS;
        await capture.stop();
        if (discarded) return discarded;
        send(capture, 'playlist.m3u8', capture.getPlaylistPath(), true);
        await queue;
        if (discarded) return discarded;
        await capture.cleanup();
      })();
      return stopped;
    },
    discard() {
      if (!discarded) {
        let done = (): void => {};
        discarded = new Promise<void>((resolve) => { done = resolve; });   // set before anything else runs
        void discard().finally(done);
      }
      return discarded;
    },
  };
}
