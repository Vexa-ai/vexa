/**
 * Jitsi's placeholder audio stream (`mixedmslabel`) is not a participant: it is never mirrored, by
 * either track path, while a participant's stream on the same connection is.
 */
import { installRemoteAudioHook } from '../remote-audio-hook.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const win: any = globalThis as any;
win.window = win;
win.document = { body: { appendChild: () => {} }, addEventListener: () => {},
  createElement: () => ({ dataset: {}, style: {}, srcObject: null, play: () => Promise.resolve() }) };
win.MediaStream = class { constructor(public tracks: any[] = [], public id = 'made-here') {} getAudioTracks() { return this.tracks; } };

class FakePC {
  private listeners: ((e: any) => void)[] = [];
  private handler: ((e: any) => void) | null = null;
  addEventListener(type: string, fn: (e: any) => void): void { if (type === 'track') this.listeners.push(fn); }
  get ontrack() { return this.handler; }
  set ontrack(fn: any) { this.handler = fn; }
  emit(e: any): void { for (const fn of this.listeners) fn(e); this.handler?.(e); }
}
win.RTCPeerConnection = FakePC;
check('the hook installs', installRemoteAudioHook() === true);

const pc = new win.RTCPeerConnection();
let pageSaw = 0;
pc.ontrack = () => { pageSaw++; };
const emit = (streamId: string, trackId: string) => {
  const track = { id: trackId, kind: 'audio' };
  pc.emit({ track, streams: [new win.MediaStream([track], streamId)] });
};

emit('mixedmslabel', 'mixedlabelaudio0');
check('the placeholder is not mirrored', win.__vexaCapturedRemoteAudioStreams.length === 0
  && win.__vexaInjectedAudioElements.length === 0, `n=${win.__vexaCapturedRemoteAudioStreams.length}`);
check('the page still gets its event', pageSaw === 1, `n=${pageSaw}`);
emit('remote-audio-1', 'remote-track-1');
check('a participant on the same connection is mirrored once', win.__vexaCapturedRemoteAudioStreams.length === 1
  && win.__vexaCapturedRemoteAudioStreams[0].getAudioTracks()[0].id === 'remote-track-1', `n=${win.__vexaCapturedRemoteAudioStreams.length}`);

if (failed) { console.error(`\n❌ jitsi-placeholder: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ jitsi-placeholder: nobody is mirrored for the placeholder.');
