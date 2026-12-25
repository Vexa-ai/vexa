/** Screen recording: when it runs, and how its files reach the server. No ffmpeg, no browser. */
import '../../../scripts/test-clock.mjs';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { captureArgs, videoEncoderArgs } from '@vexa/recording';
import type { Invocation } from '../../config/index.js';
import { playlistOf, startVideoRecording, stopBoth, wantsVideoCapture, type Capture } from '../video-recording.js';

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
    discard: async () => {}, cleanup: async () => { cleaned++; }, getStartTime: () => 42, getPlaylistPath: () => playlist,
  };
  const sent: string[] = [];
  let refusals = 2;
  const { stop } = startVideoRecording(inv, {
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
  const { stop: stopBroken } = startVideoRecording(inv, {
    log: (m) => { gaveUp ||= m.includes('not uploaded'); }, retryDelayMs: 1,
    capture: (onFile) => { emit = onFile; return capture; }, upload: async () => { throw new Error('down'); },
  });
  await stopBroken();
  check('a server that never answers does not hold the bot', gaveUp);

  // Somebody refuses while one segment waits to be sent and another is being written.
  const text = ['#EXTM3U', '#EXT-X-VERSION:7', '#EXT-X-MAP:URI="init.mp4"', '#EXTINF:15.0,', 'chunk-00000.m4s', '#EXTINF:15.0,', 'chunk-00001.m4s', ''].join('\n');
  fs.writeFileSync(playlist, text);
  const kept: string[] = [], bodies: string[] = [];
  let answer: (() => void) | undefined;
  let ended = 0;
  const refused = startVideoRecording(inv, {
    log: () => {}, retryDelayMs: 1,
    capture: (onFile) => { emit = onFile; return { ...capture, discard: async () => { ended++; } }; },
    upload: async (d, name, isFinal) => {
      if (name === 'chunk-00000.m4s') await new Promise<void>((r) => { answer = r; });
      kept.push(`${name}${isFinal ? '!' : ''}`); bodies.push(d.toString());
    },
  });
  emit('init.mp4', file('init.mp4'));
  emit('chunk-00000.m4s', file('chunk-00000.m4s'));
  emit('chunk-00001.m4s', file('chunk-00001.m4s'));
  while (!answer) await new Promise((r) => setTimeout(r, 2));     // the first segment is on its way
  const gone = refused.discard();
  (answer as () => void)();
  await gone;
  await refused.stop();
  check('after a refusal nothing that was not sent goes out', kept.join(' ') === 'init.mp4 chunk-00000.m4s playlist.m3u8!' && ended === 1);
  const closed = bodies[bodies.length - 1];
  check('the closed playlist names only what the server has', closed.includes('chunk-00000.m4s') && !closed.includes('chunk-00001') && closed.trimEnd().endsWith('#EXT-X-ENDLIST'));
  check('a playlist keeps its head and each segment\'s own tags', playlistOf(text, new Set(['chunk-00001.m4s'])).split('\n').join('|')
    === '#EXTM3U|#EXT-X-VERSION:7|#EXT-X-MAP:URI="init.mp4"|#EXTINF:15.0,|chunk-00001.m4s|#EXT-X-ENDLIST|');

  // Storage gives up one segment at the end: no playlist names it.
  fs.writeFileSync(playlist, text);
  const lists: string[] = [];
  const lost = startVideoRecording(inv, {
    log: () => {}, retryDelayMs: 1,
    capture: (onFile) => {
      emit = onFile;
      return { ...capture, stop: async () => { fs.writeFileSync(playlist, `${text}#EXT-X-ENDLIST\n`); } };
    },
    upload: async (d, name) => {
      if (name === 'chunk-00001.m4s') throw new Error('503');
      if (name === 'playlist.m3u8') lists.push(d.toString());
    },
  });
  emit('init.mp4', file('init.mp4'));
  emit('chunk-00000.m4s', file('chunk-00000.m4s'));
  emit('chunk-00001.m4s', file('chunk-00001.m4s'));
  emit('playlist.m3u8', playlist);
  while (lists.length < 1) await new Promise((r) => setTimeout(r, 2));   // the live playlist is out
  await lost.stop();
  check('no playlist names a segment that was not uploaded', lists.length === 2
    && lists.every((l) => l.includes('chunk-00000.m4s') && !l.includes('chunk-00001')));
  check('only the last playlist is closed', !lists[0]?.includes('#EXT-X-ENDLIST') && !!lists[1]?.trimEnd().endsWith('#EXT-X-ENDLIST'));
  fs.rmSync(dir, { recursive: true, force: true });

  let videoStopped = false;
  const audioError = await stopBoth(async () => { throw new Error('audio'); }, async () => { videoStopped = true; }).catch((e: Error) => e.message);
  check('the picture is stopped even when stopping the audio throws', videoStopped && audioError === 'audio');
  if (failed) { console.error(`${failed} failed`); process.exit(1); }
}
void main();
