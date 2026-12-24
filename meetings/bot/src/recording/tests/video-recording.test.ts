/** Screen recording: when it runs, and how its files reach the server. No ffmpeg, no browser. */
import '../../../scripts/test-clock.mjs';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { captureArgs, videoEncoderArgs } from '@vexa/recording';
import type { Invocation } from '../../config/index.js';
import { startVideoRecording, stopBoth, wantsVideoCapture, type Capture } from '../video-recording.js';

let failed = 0;
const check = (name: string, ok: boolean): void => { console.log(`  ${ok ? '✅' : '❌'} ${name}`); if (!ok) failed++; };
const throws = (f: () => unknown): boolean => { try { f(); return false; } catch { return true; } };

const inv = { recordingEnabled: true, captureModes: ['audio', 'video'], connectionId: 's1', recordingUploadUrl: 'http://api.test/internal/recordings/upload' } as unknown as Invocation;

check('off unless the deployment turns it on', !wantsVideoCapture(inv, {}) && !wantsVideoCapture(inv, { RECORD_VIDEO: 'false' }) && !wantsVideoCapture(inv, { RECORD_VIDEO: '' }));
check('on for a recorded meeting', wantsVideoCapture(inv, { RECORD_VIDEO: 'true' }));
check('never for a meeting that is not recorded', !wantsVideoCapture({ ...inv, recordingEnabled: false } as Invocation, { RECORD_VIDEO: 'true' }));

check('a codec the accelerator lacks is refused', throws(() => videoEncoderArgs('vp9', 'nvenc')) && throws(() => videoEncoderArgs('h264', 'x')) && throws(() => videoEncoderArgs('x', 'none')));
const args = captureArgs('/d', { DISPLAY: ':7' });
check('reads this bot\'s display and the recording sink', args[args.indexOf('-draw_mouse') + 7] === ':7' && args.includes('record_sink.monitor') && args.includes('-nostdin'));

async function main(): Promise<void> {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'video-test-'));
  const file = (n: string): string => { const p = path.join(dir, n); fs.writeFileSync(p, n); return p; };
  const playlist = file('playlist.m3u8');
  let emit: (n: string, p: string) => void = () => {};
  let cleaned = 0;
  const capture: Capture = {
    start: () => {}, stop: async () => { emit('chunk-00001.m4s', file('chunk-00001.m4s')); },
    cleanup: async () => { cleaned++; }, getStartTime: () => 42, getPlaylistPath: () => playlist,
  };
  const sent: string[] = [];
  let refusals = 2;
  const stop = startVideoRecording(inv, {
    log: () => {}, retryDelayMs: 1,
    capture: (onFile) => { emit = onFile; return capture; },
    upload: async (_d, name, isFinal, at) => {
      if (refusals-- > 0) throw new Error('409');
      sent.push(`${name}${isFinal ? '!' : ''}@${at}`);
    },
  });
  emit('init.mp4', file('init.mp4'));
  emit('chunk-00000.m4s', file('chunk-00000.m4s'));
  emit('playlist.m3u8', playlist);
  while (sent.length < 3) await new Promise((r) => setTimeout(r, 2));
  await stop();
  await stop();
  check('files arrive in order, retried, the closed playlist last', sent.join(' ') === 'init.mp4@42 chunk-00000.m4s@42 playlist.m3u8@42 chunk-00001.m4s@42 playlist.m3u8!@42');
  check('a sent segment leaves the disk', !fs.existsSync(path.join(dir, 'chunk-00000.m4s')));
  check('stopping twice stops once', cleaned === 1);

  let gaveUp = false;
  const stopBroken = startVideoRecording(inv, {
    log: (m) => { gaveUp ||= m.includes('not uploaded'); }, retryDelayMs: 1,
    capture: (onFile) => { emit = onFile; return capture; }, upload: async () => { throw new Error('down'); },
  });
  await stopBroken();
  check('a server that never answers does not hold the bot', gaveUp);
  fs.rmSync(dir, { recursive: true, force: true });

  let videoStopped = false;
  const audioError = await stopBoth(async () => { throw new Error('audio'); }, async () => { videoStopped = true; }).catch((e: Error) => e.message);
  check('the picture is stopped even when stopping the audio throws', videoStopped && audioError === 'audio');
  if (failed) { console.error(`${failed} failed`); process.exit(1); }
}
void main();
