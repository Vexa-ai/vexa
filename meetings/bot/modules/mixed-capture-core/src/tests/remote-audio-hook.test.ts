/**
 * webrtc-dedup — one remote track must yield ONE mirrored stream.
 *
 * The hook patches RTCPeerConnection twice over: it calls `addEventListener('track', handleTrack)`
 * AND wraps the `ontrack` setter. Both fire for the same RTCTrackEvent, so before the dedup every
 * remote track was mirrored twice — two <audio> elements and, more importantly, the same audio
 * pushed twice into `__vexaCapturedRemoteAudioStreams`. The mixed lane then summed both copies
 * into one AudioContext destination, feeding every word to the transcriber twice.
 *
 * Pure DOM/WebRTC stubs — no browser, no meeting. What is asserted is the mirroring bookkeeping,
 * which is where the doubling entered.
 *
 * Run: npx tsx src/webrtc-dedup.test.ts
 */
let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

// ── Minimal browser surface the hook touches. ──
const el = () => ({ dataset: {} as Record<string, string>, style: {} as Record<string, string>,
  srcObject: null as unknown, autoplay: false, muted: false, volume: 0, play: () => Promise.resolve() });
const win: any = globalThis as any;
win.window = win;
win.document = { body: { appendChild: () => {} }, createElement: () => el(), addEventListener: () => {} };
let streamSeq = 0;
win.MediaStream = class { tracks: any[]; id: string; constructor(t: any[] = [], id = `s${++streamSeq}`) { this.tracks = t; this.id = id; } getAudioTracks() { return this.tracks; } };

/** A peer connection that, like the real patched one, delivers each track event down BOTH paths. */
class FakePC {
  private listeners: ((e: any) => void)[] = [];
  private _ontrack: ((e: any) => void) | null = null;
  addEventListener(type: string, fn: (e: any) => void): void { if (type === 'track') this.listeners.push(fn); }
  /** Fire ONE track event the way the browser does — every listener AND the ontrack handler. */
  emit(event: any): void {
    for (const fn of this.listeners) fn(event);
    (this as any).ontrack?.(event);
  }
  close(): void { /* unused */ }
}
// `ontrack` must be a PROTOTYPE ACCESSOR, as it is in a real RTCPeerConnection: the hook only
// wraps the setter when it finds one on the prototype (getOwnPropertyDescriptor(...).set). Declared
// as a plain instance field, the wrapper silently never installs — the second mirroring path is
// absent and the very bug under test cannot occur, so the test would pass against broken code.
Object.defineProperty(FakePC.prototype, 'ontrack', {
  get(this: any) { return this._ontrack; },
  set(this: any, fn: any) { this._ontrack = fn; },
  configurable: true, enumerable: true,
});
win.RTCPeerConnection = FakePC as any;

const { installRemoteAudioHook } = await import('../remote-audio-hook.js');

check('hook installs over the stubbed RTCPeerConnection', installRemoteAudioHook({ log: () => {} }) === true);

// The hook patched the constructor; build a connection through the patched global.
const pc: any = new (globalThis as any).RTCPeerConnection();
// THE DOUBLE PATH. The hook registers handleTrack via addEventListener AND wraps the `ontrack`
// SETTER — but the wrapper is only installed once the page assigns ontrack, which the Teams app
// does. Assigning it here is what makes this stub reproduce the real double-mirror; without this
// line only one path is live and the bug is invisible.
pc.ontrack = () => { /* the meeting app's own handler */ };
const track = { id: 'mainAudio-abc123', kind: 'audio' };
const stream = new win.MediaStream([track]);
pc.emit({ track, streams: [stream] });

check('ONE track event yields ONE mirrored stream (not two)',
  win.__vexaCapturedRemoteAudioStreams.length === 1, `n=${win.__vexaCapturedRemoteAudioStreams.length}`);
check('ONE track event yields ONE injected <audio> element',
  win.__vexaInjectedAudioElements.length === 1, `n=${win.__vexaInjectedAudioElements.length}`);

// A REPEAT of the same track (a renegotiation re-firing it) must not mirror again.
pc.emit({ track, streams: [stream] });
check('a re-fired event for the same track does not mirror again',
  win.__vexaCapturedRemoteAudioStreams.length === 1, `n=${win.__vexaCapturedRemoteAudioStreams.length}`);

// A genuinely DIFFERENT track still gets mirrored — the dedup keys on identity, not on count.
const track2 = { id: 'dominantSpeaker-9', kind: 'audio' };
pc.emit({ track: track2, streams: [new win.MediaStream([track2])] });
check('a different track is still mirrored (dedup is by identity, not a cap)',
  win.__vexaCapturedRemoteAudioStreams.length === 2, `n=${win.__vexaCapturedRemoteAudioStreams.length}`);

// Video is not our business.
pc.emit({ track: { id: 'video-1', kind: 'video' }, streams: [] });
check('video tracks are ignored', win.__vexaCapturedRemoteAudioStreams.length === 2,
  `n=${win.__vexaCapturedRemoteAudioStreams.length}`);

// A new track object reusing the id is mirrored once, under its own stream id.
const n0 = win.__vexaCapturedRemoteAudioStreams.length;
const pcNew: any = new (globalThis as any).RTCPeerConnection();
const again = { id: 'mainAudio-abc123', kind: 'audio' };
pcNew.emit({ track: again, streams: [new win.MediaStream([again], stream.id)] });
pcNew.emit({ track: again, streams: [new win.MediaStream([again], stream.id)] });
const added = win.__vexaCapturedRemoteAudioStreams.slice(n0);
check('a new connection reusing a track id is mirrored once', added.length === 1, `n=${added.length}`);
check('it gets a stream id of its own', added[0]?.id !== stream.id, String(added[0]?.id));
check('it carries the new track', added[0]?.getAudioTracks()[0] === again);

// Two audio tracks that arrive together in ONE stream each get a stream of their own.
const n1 = win.__vexaCapturedRemoteAudioStreams.length;
const t1 = { id: 'multi-1', kind: 'audio' }, t2 = { id: 'multi-2', kind: 'audio' };
const pair = new win.MediaStream([t1, t2]);
pcNew.emit({ track: t1, streams: [pair] });
pcNew.emit({ track: t2, streams: [pair] });
const both = win.__vexaCapturedRemoteAudioStreams.slice(n1);
check('two tracks of one stream are both mirrored, each under a stream of its own',
  both.length === 2 && both[0].id !== both[1].id && both[0].getAudioTracks()[0] === t1 && both[1].getAudioTracks()[0] === t2,
  both.map((s: any) => s.id).join(','));

// ── TEAMS SHARES ONE PAGE STREAM ACROSS RECEIVE TRACKS (a field capture finding). ──
// Teams groups receive tracks under one msid, so several track events carry the SAME
// event.streams[0], and it swaps tracks inside that object as it renegotiates. Mirroring that
// shared object meant the mixer (which dedups by stream id) never connected the second track, and
// createMediaStreamSource bound whichever audio track the stream held first — on the live test a
// dead one: `main-audio-silent` every 2 s, streamCount 3, while the host spoke. Each mirrored
// stream must hold exactly ONE track, its own, whatever the page does with its stream later.
{
  const before = win.__vexaCapturedRemoteAudioStreams.length;
  const dead = { id: 'mainAudio-23001', kind: 'audio' };
  const live = { id: 'mainAudio-23002', kind: 'audio' };
  const shared = new win.MediaStream([dead]);
  pc.emit({ track: dead, streams: [shared] });
  shared.tracks.push(live);                       // Teams adds the new track to the SAME stream…
  pc.emit({ track: live, streams: [shared] });
  shared.tracks.splice(0, 1);                     // …and drops the old one from it
  const mirrored = win.__vexaCapturedRemoteAudioStreams.slice(before);
  check('two tracks in one shared page stream yield two DISTINCT mirrored streams',
    mirrored.length === 2 && mirrored[0] !== mirrored[1] && mirrored[0] !== shared && mirrored[1] !== shared,
    `n=${mirrored.length}`);
  check('each mirrored stream holds exactly its own track (stream identity == track identity)',
    mirrored[0]?.getAudioTracks().length === 1 && mirrored[0].getAudioTracks()[0] === dead
      && mirrored[1]?.getAudioTracks().length === 1 && mirrored[1].getAudioTracks()[0] === live,
    JSON.stringify(mirrored.map((m: any) => m.getAudioTracks().map((t: any) => t.id))));
  check('the page mutating its own stream does not change what was mirrored',
    mirrored[1].getAudioTracks()[0].id === 'mainAudio-23002' && shared.getAudioTracks().length === 1);
}

if (failed) { console.error(`\n❌ webrtc-dedup: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ webrtc-dedup: each remote audio track is mirrored exactly once, so the mixer cannot sum a track with itself.');
