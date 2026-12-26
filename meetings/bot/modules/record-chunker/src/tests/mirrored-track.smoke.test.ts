/**
 * mirrored-track.smoke — a remote track is in the recording mix once, whichever elements play it.
 *
 * On Teams and Zoom the remote-audio hook mirrors every remote track into an injected <audio> with a
 * stream of its own, while the page plays the same track from the page's stream. The mixer tells
 * streams apart by id, so it has to know that the two carry one track.
 */
class FakeTrack {
  readyState: 'live' | 'ended' = 'live';
  constructor(public id: string) {}
}
class FakeMediaStream {
  private static n = 0;
  id = `s${FakeMediaStream.n++}`;
  constructor(public tracks: FakeTrack[] = []) {}
  getAudioTracks() { return this.tracks; }
}
const connected = new Set<FakeMediaStream>();
class FakeAudioContext {
  resume() { return Promise.resolve(); }
  close() { return Promise.resolve(); }
  createMediaStreamDestination() { return { stream: new FakeMediaStream() }; }
  createMediaStreamSource(s: FakeMediaStream) {
    return { connect() { connected.add(s); }, disconnect() { connected.delete(s); } };
  }
}
class FakeMediaRecorder {
  static isTypeSupported() { return true; }
  onstop: (() => void) | null = null;
  state = 'inactive';
  mimeType = 'audio/webm';
  start() { this.state = 'recording'; }
  stop() { this.state = 'inactive'; this.onstop?.(); }
  requestData() {}
}
const elements: any[] = [];
Object.assign(globalThis as any, {
  btoa: (s: string) => Buffer.from(s, 'binary').toString('base64'),
  MediaStream: FakeMediaStream, AudioContext: FakeAudioContext, MediaRecorder: FakeMediaRecorder,
  window: { logBot() {}, MediaRecorder: FakeMediaRecorder },
  document: { querySelectorAll: () => elements },
});

import '../../../../scripts/test-clock.mjs';
import { createRecordingTap } from '../index';

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let failed = 0;
const check = (name: string, ok: boolean) => { console.log(`  ${ok ? '✅' : '❌'} ${name}`); if (!ok) failed++; };
const pageElement = (...tracks: FakeTrack[]) => ({ srcObject: new FakeMediaStream(tracks), dataset: {} });
const mirrorOf = (track: FakeTrack) => ({ srcObject: new FakeMediaStream([track]), dataset: { vexaInjected: 'true' } });
/** How many connected sources carry this track. */
const timesMixed = (t: FakeTrack) => [...connected].filter((s) => s.tracks.includes(t)).length;

async function record(els: any[], body: () => Promise<void>): Promise<void> {
  elements.splice(0, elements.length, ...els);
  const tap = createRecordingTap({ scanIntervalMs: 10, onChunk: async () => true });
  await tap.start();
  await body();
  await tap.stop();
  connected.clear();
}

async function main() {
  const a = new FakeTrack('a');
  await record([pageElement(a), mirrorOf(a)], async () => {
    check('a track the page plays and the hook mirrors is mixed once', timesMixed(a) === 1);
  });

  const b = new FakeTrack('b');
  await record([pageElement(b)], async () => {
    check('without a mirror the page stream is mixed', timesMixed(b) === 1);
    elements.push(mirrorOf(b));
    await sleep(50);
    check('a mirror that appears later replaces the page stream', timesMixed(b) === 1);
    elements.pop();
    await sleep(50);
    check('the track is still mixed once after the mirror element leaves the page', timesMixed(b) === 1);
  });

  const c = new FakeTrack('c');
  const d = new FakeTrack('d');
  await record([pageElement(c, d), mirrorOf(c)], async () => {
    check('a page stream with a track no mirror carries stays in the mix', timesMixed(d) === 1);
  });

  const e = new FakeTrack('e');
  await record([pageElement(e), pageElement(e)], async () => {
    check('with no mirrors on the page every page stream is mixed', timesMixed(e) === 2);
  });

  if (failed) { console.log(`❌ FAIL — ${failed} check(s)`); process.exit(1); }
  console.log('✅ PASS — each remote track is recorded once');
  process.exit(0);
}
main().catch((err) => { console.error('❌ FAIL —', err?.message || err); process.exit(1); });
