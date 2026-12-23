/**
 * RecordingCaptureService — records the bot's display and the meeting's sound as live HLS.
 *
 * One ffmpeg reads the X display (x11grab) and the PulseAudio monitor the browser plays into, on one
 * clock, and writes fragmented-MP4 HLS: `init.mp4`, `chunk-<NNNNN>.m4s` and a growing `playlist.m3u8`.
 * Each file is handed to `onFile` once it is safe to upload, so a bot that is killed leaves a playable
 * recording behind. HLS plays natively in Safari and iOS and through hls.js elsewhere.
 *
 * The encoder is RECORD_VIDEO_CODEC × VIDEO_HWACCEL; a pair that cannot encode is refused at start.
 */
import { spawn, ChildProcess } from 'child_process';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { log } from '../log';

export interface RecordingCaptureOptions {
  /** Called with each file's name and path: segments and init once, the playlist on every change. */
  onFile: (name: string, absPath: string) => void;
  env?: NodeJS.ProcessEnv;
}

type VideoCodec = 'h264' | 'hevc' | 'vp9' | 'av1';

const SEGMENT_SECONDS = '15';
const FRAMES_PER_SECOND = '10';
/** The size both bot images start their X display with. */
const DISPLAY_SIZE = '1920x1080';
export const RECORD_AUDIO_SOURCE = 'record_sink.monitor';

/** The ffmpeg output arguments for a codec and an accelerator. Throws on a pair that does not exist. */
export function videoEncoderArgs(codec: string, hwaccel: string): string[] {
  const MATRIX: Record<VideoCodec, Record<string, string[] | null>> = {
    h264: {
      none:  ['-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-crf', '28', '-pix_fmt', 'yuv420p'],
      nvenc: ['-c:v', 'h264_nvenc', '-preset', 'p2', '-cq', '28', '-pix_fmt', 'yuv420p'],
      vaapi: ['-vf', 'format=nv12,hwupload', '-c:v', 'h264_vaapi', '-qp', '28'],
    },
    hevc: {
      // hvc1 tag is REQUIRED for Apple/Safari HLS playback (hev1 won't play natively).
      none:  ['-c:v', 'libx265', '-preset', 'ultrafast', '-crf', '28', '-pix_fmt', 'yuv420p', '-tag:v', 'hvc1'],
      nvenc: ['-c:v', 'hevc_nvenc', '-preset', 'p2', '-cq', '28', '-pix_fmt', 'yuv420p', '-tag:v', 'hvc1'],
      vaapi: ['-vf', 'format=nv12,hwupload', '-c:v', 'hevc_vaapi', '-qp', '28', '-tag:v', 'hvc1'],
    },
    vp9: {
      none:  ['-c:v', 'libvpx-vp9', '-b:v', '0', '-crf', '32', '-deadline', 'realtime', '-cpu-used', '8', '-pix_fmt', 'yuv420p'],
      nvenc: null, // NVENC has no VP9 encoder
      vaapi: ['-vf', 'format=nv12,hwupload', '-c:v', 'vp9_vaapi', '-qp', '32'],
    },
    av1: {
      none:  ['-c:v', 'libsvtav1', '-preset', '10', '-crf', '32', '-pix_fmt', 'yuv420p'],
      nvenc: ['-c:v', 'av1_nvenc', '-preset', 'p2', '-cq', '32', '-pix_fmt', 'yuv420p'], // RTX 40-series+
      vaapi: ['-vf', 'format=nv12,hwupload', '-c:v', 'av1_vaapi', '-qp', '32'],           // Intel Arc+
    },
  };
  const byHw = MATRIX[codec as VideoCodec];
  if (!byHw) throw new Error(`RECORD_VIDEO_CODEC="${codec}" not supported (h264|hevc|vp9|av1)`);
  const args = byHw[hwaccel];
  if (args === null) throw new Error(`VIDEO_HWACCEL="${hwaccel}" cannot encode ${codec}`);
  if (!args) throw new Error(`VIDEO_HWACCEL="${hwaccel}" unknown (none|nvenc|vaapi)`);
  return args;
}

/** The whole ffmpeg command line for one recording into `dir`. */
export function captureArgs(dir: string, env: NodeJS.ProcessEnv): string[] {
  const hwaccel = (env.VIDEO_HWACCEL || 'none').toLowerCase();
  const codec = (env.RECORD_VIDEO_CODEC || 'h264').toLowerCase();
  return [
    '-nostdin', '-y', '-loglevel', 'error',
    ...(hwaccel === 'vaapi' ? ['-vaapi_device', '/dev/dri/renderD128'] : []),
    '-f', 'x11grab', '-draw_mouse', '0', '-framerate', FRAMES_PER_SECOND, '-video_size', DISPLAY_SIZE, '-i', env.DISPLAY || ':99',
    '-f', 'pulse', '-i', RECORD_AUDIO_SOURCE,
    '-map', '0:v:0', '-map', '1:a:0',
    ...videoEncoderArgs(codec, hwaccel),
    '-c:a', 'aac', '-b:a', '128k',
    // A keyframe on each segment boundary, so every segment decodes on its own.
    '-force_key_frames', `expr:gte(t,n_forced*${SEGMENT_SECONDS})`,
    '-f', 'hls', '-hls_time', SEGMENT_SECONDS, '-hls_list_size', '0',
    // `event`: the playlist grows with each segment, and a clean stop closes it.
    '-hls_playlist_type', 'event', '-hls_segment_type', 'fmp4', '-hls_flags', 'independent_segments',
    '-hls_fmp4_init_filename', 'init.mp4',
    '-hls_segment_filename', path.join(dir, 'chunk-%05d.m4s'),
    path.join(dir, 'playlist.m3u8'),
  ];
}

export class RecordingCaptureService {
  private proc: ChildProcess | null = null;
  private running = false;
  private startTime = 0;
  private readonly dir: string;
  private watcher: fs.FSWatcher | null = null;
  private readonly emitted = new Set<string>();   // segments and init; the playlist is sent each time

  constructor(private readonly opts: RecordingCaptureOptions) {
    this.dir = fs.mkdtempSync(path.join(os.tmpdir(), 'hls-'));
  }

  start(): void {
    const args = captureArgs(this.dir, this.opts.env ?? process.env);
    this.proc = spawn('ffmpeg', args, { stdio: ['ignore', 'ignore', 'pipe'] });
    this.running = true;
    this.startTime = Date.now();
    this.proc.stderr?.on('data', (d: Buffer) => log(`[RecordingCapture] ffmpeg: ${d.toString().trim().slice(0, 500)}`));
    this.proc.on('exit', (code) => { this.running = false; log(`[RecordingCapture] ffmpeg exited ${code}`); });
    this.proc.on('error', (e) => { this.running = false; log(`[RecordingCapture] ffmpeg did not start: ${e.message}`); });
    this.startWatcher();
  }

  /** SIGTERM lets ffmpeg write the last segment and close the playlist; then hand over what is left. */
  stop(): Promise<void> {
    if (!this.proc || !this.running) { this.finalize(); return Promise.resolve(); }
    const proc = this.proc;
    return new Promise((resolve) => {
      const kill = setTimeout(() => proc.kill('SIGKILL'), 15_000);
      proc.once('exit', () => { clearTimeout(kill); this.finalize(); resolve(); });
      proc.kill('SIGTERM');
    });
  }

  async cleanup(): Promise<void> {
    await fs.promises.rm(this.dir, { recursive: true, force: true }).catch(() => { /* best-effort */ });
  }

  getStartTime(): number { return this.startTime; }
  getPlaylistPath(): string { return path.join(this.dir, 'playlist.m3u8'); }

  private startWatcher(): void {
    this.watcher = fs.watch(this.dir, (_e, filename) => {
      // ffmpeg names a segment in the playlist once it is complete: send what is named, then the playlist.
      if (filename?.toString().startsWith('playlist.m3u8')) this.emitListed();
    });
    this.watcher.on('error', (e) => log(`[RecordingCapture] watcher failed: ${String(e)}`));
  }

  private emitListed(): void {
    let text = '';
    try { text = fs.readFileSync(this.getPlaylistPath(), 'utf8'); } catch { return; }   // not written yet
    const names = text.match(/init\.mp4|chunk-\d+\.m4s/g);
    if (!names) return;
    for (const name of names) this.emit(name, false);
    this.emit('playlist.m3u8', true);
  }

  private emit(name: string, always: boolean): void {
    if (!always && this.emitted.has(name)) return;
    const abs = path.join(this.dir, name);
    try { if (fs.statSync(abs).size === 0) return; } catch { return; }   // not written yet; a later event sends it
    if (!always) this.emitted.add(name);
    this.opts.onFile(name, abs);
  }

  private finalize(): void {
    this.watcher?.close();
    this.watcher = null;
    const files = (() => { try { return fs.readdirSync(this.dir).sort(); } catch { return []; } })();
    // Segments first: a playlist is sent only after the parts it names.
    for (const f of files) if (/^(init\.mp4|chunk-\d+\.m4s)$/.test(f)) this.emit(f, false);
  }
}
