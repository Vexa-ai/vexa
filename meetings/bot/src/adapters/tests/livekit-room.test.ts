/**
 * The LiveKit adapter maps the SDK's room onto `CallRoom` (#1783): joins, leaves, audio frames of
 * microphone tracks only, participants already present, and a disconnect — and it subscribes only to
 * what it reads. Offline: a fake SDK.
 *
 * Run: tsx src/adapters/tests/livekit-room.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { createLiveKitRoom, type LiveKitSdk, type LkParticipant, type LkPublication } from '../livekit-room.js';
import type { CallAudioFrame } from '../../orchestrator/call/index.js';

let passed = 0, failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  if (cond) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ''}`); failed++; }
};

const AUDIO = 1, VIDEO = 2;
let lastRoom: any = null;
/** A publication that records what the listener asked of it. */
const pub = (kind: number, source: number): LkPublication & { asked: boolean[] } => {
  const asked: boolean[] = [];
  return { kind, source, asked, setSubscribed: (v: boolean) => { asked.push(v); } };
};
const adaMic = pub(AUDIO, 2), adaCamera = pub(VIDEO, 1), adaScreenAudio = pub(AUDIO, 4), adaScreen = pub(VIDEO, 3);
const sdk: LiveKitSdk = {
  Room: class {
    remoteParticipants = new Map<string, LkParticipant>([['u:7', { identity: 'u:7', name: 'Ada',
      trackPublications: new Map<string, LkPublication>([['m', adaMic], ['c', adaCamera], ['sa', adaScreenAudio], ['s', adaScreen]]) }]]);
    handlers = new Map<string, (...a: any[]) => void>();
    connected: { url: string; token: string; opts: unknown } | null = null;
    disconnected = 0;
    constructor() { lastRoom = this; }
    on(e: string, cb: (...a: any[]) => void) { this.handlers.set(e, cb); return this; }
    async connect(url: string, token: string, opts: unknown) { this.connected = { url, token, opts }; }
    async disconnect() { this.disconnected++; }
  } as never,
  AudioStream: class {
    constructor(public track: { frames: CallAudioFrame[] }, public o: unknown) {}
    async *[Symbol.asyncIterator]() { for (const f of this.track.frames) yield f; }
  } as never,
  RoomEvent: { ParticipantConnected: 'pc', ParticipantDisconnected: 'pd', ParticipantAttributesChanged: 'pa', TrackPublished: 'tp', TrackSubscribed: 'ts', Disconnected: 'd' },
  TrackKind: { KIND_AUDIO: AUDIO },
};

const events: string[] = [];
const room = createLiveKitRoom({ sdk, url: 'ws://livekit:7880', token: 'tok' });
await room.connect({
  participantJoined: (p) => events.push(`join ${p.identity} ${p.name}`),
  participantLeft: (p) => events.push(`left ${p.identity} ${p.left}`),
  participantChose: () => {},
  audio: (p, f) => events.push(`audio ${p.identity} ${p.source ?? 'mic'} ${f.data.length}`),
  disconnected: (r) => events.push(`gone ${r}`),
});
check('connects with the listener token, subscribing to nothing on its own',
  lastRoom.connected.url === 'ws://livekit:7880' && lastRoom.connected.token === 'tok'
  && (lastRoom.connected.opts as { autoSubscribe: boolean }).autoSubscribe === false);
check('a participant already there: their microphone and shared-screen audio are subscribed, no video',
  adaMic.asked.join() === 'true' && adaScreenAudio.asked.join() === 'true'
  && adaCamera.asked.length === 0 && adaScreen.asked.length === 0,
  [adaMic, adaCamera, adaScreenAudio, adaScreen].map((x) => x.asked.join()).join('|'));
const lateMic = pub(AUDIO, 2), lateCamera = pub(VIDEO, 1);
lastRoom.handlers.get('tp')(lateMic, { identity: 'u:8', name: 'Grace' });
lastRoom.handlers.get('tp')(lateCamera, { identity: 'u:8', name: 'Grace' });
check('a track published later is subscribed only when it is read',
  lateMic.asked.join() === 'true' && lateCamera.asked.length === 0);
check('a participant already there is a join', events[0] === 'join u:7 Ada', events.join('|'));
lastRoom.handlers.get('pc')({ identity: 'u:8', name: 'Grace' });
const frame = { data: new Int16Array(160), sampleRate: 16000, channels: 1 };
lastRoom.handlers.get('ts')({ kind: AUDIO, frames: [frame, frame] }, {}, { identity: 'u:8', name: 'Grace' });
lastRoom.handlers.get('ts')({ kind: VIDEO, frames: [frame] }, {}, { identity: 'u:8', name: 'Grace' });
await new Promise((r) => setTimeout(r, 10));
check('microphone frames reach the handler, camera tracks are not read',
  events.filter((e) => e.startsWith('audio u:8 mic 160')).length === 2, events.join('|'));
// A shared screen with sound: its audio track is its own source, told apart from the microphone.
lastRoom.handlers.get('ts')({ kind: AUDIO, frames: [frame] }, { source: 4 }, { identity: 'u:8', name: 'Grace' });
lastRoom.handlers.get('ts')({ kind: AUDIO, frames: [frame] }, { source: 2 }, { identity: 'u:7', name: 'Ada' });
lastRoom.handlers.get('ts')({ kind: VIDEO, frames: [frame] }, { source: 3 }, { identity: 'u:8', name: 'Grace' });
await new Promise((r) => setTimeout(r, 10));
check('shared-screen audio is read and marked as the shared screen',
  events.filter((e) => e === 'audio u:8 screen_share_audio 160').length === 1, events.join('|'));
check('a microphone publication is read as the person\'s voice',
  events.filter((e) => e === 'audio u:7 mic 160').length === 1, events.join('|'));
check('screen video is never read', events.filter((e) => e.startsWith('audio') ).length === 4, events.join('|'));
lastRoom.handlers.get('pd')({ identity: 'u:8', disconnectReason: 1 });
lastRoom.handlers.get('pc')({ identity: 'u:9', name: 'Lin' });
lastRoom.handlers.get('pd')({ identity: 'u:9', disconnectReason: 0 });
lastRoom.handlers.get('d')('ROOM_DELETED');
check('leaves and the room going away are reported', events.includes('left u:8 leave') && events.includes('gone ROOM_DELETED'), events.join('|'));
check('a Leave (client-initiated) is told apart from a lost connection', events.includes('left u:9 lost'), events.join('|'));
await room.disconnect();
check('disconnect leaves the room', lastRoom.disconnected === 1);

// The policy switch: shared-screen audio off ⇒ that track is never subscribed nor read; microphones still are.
for (const x of [adaMic, adaCamera, adaScreenAudio, adaScreen]) x.asked.length = 0;
const offEvents: string[] = [];
const offRoom = createLiveKitRoom({ sdk, url: 'ws://livekit:7880', token: 'tok', screenShareAudio: false });
await offRoom.connect({
  participantJoined: () => {}, participantLeft: () => {}, participantChose: () => {}, disconnected: () => {},
  audio: (p, f) => offEvents.push(`audio ${p.identity} ${p.source ?? 'mic'} ${f.data.length}`),
});
lastRoom.handlers.get('ts')({ kind: AUDIO, frames: [frame] }, { source: 4 }, { identity: 'u:8', name: 'Grace' });
lastRoom.handlers.get('ts')({ kind: AUDIO, frames: [frame] }, { source: 2 }, { identity: 'u:8', name: 'Grace' });
await new Promise((r) => setTimeout(r, 10));
check('policy off: shared-screen audio is not read, the microphone is',
  offEvents.length === 1 && offEvents[0] === 'audio u:8 mic 160', offEvents.join('|'));
check('policy off: a shared screen\'s audio already there is never subscribed, the microphone is',
  adaScreenAudio.asked.length === 0 && adaMic.asked.join() === 'true',
  [adaMic, adaScreenAudio].map((x) => x.asked.join()).join('|'));
const lateScreenAudio = pub(AUDIO, 4);
lastRoom.handlers.get('tp')(lateScreenAudio, { identity: 'u:8', name: 'Grace' });
check('policy off: a shared screen\'s audio published later is never subscribed', lateScreenAudio.asked.length === 0);
const pushed = pub(AUDIO, 4);
lastRoom.handlers.get('ts')({ kind: AUDIO, frames: [frame] }, pushed, { identity: 'u:8', name: 'Grace' });
await new Promise((r) => setTimeout(r, 10));
check('policy off: a shared screen\'s audio subscribed anyway is dropped at once and not read',
  pushed.asked.join() === 'false' && offEvents.length === 1, pushed.asked.join());
await offRoom.disconnect();

// A participant who asked not to be transcribed is not read: at their join, and when they change their mind.
{
  const heard: string[] = [];
  const cancelled: string[] = [];
  /** A track whose frames arrive when the test says so. */
  const liveTrack = (name: string) => {
    let push: (f: CallAudioFrame | null) => void = () => {};
    const waiting: (CallAudioFrame | null)[] = [];
    return {
      kind: AUDIO, send: (f: CallAudioFrame) => { waiting.push(f); push(null); },
      stream: { cancel: async () => { cancelled.push(name); waiting.push(null); push(null); },
        async *[Symbol.asyncIterator]() {
          for (;;) {
            while (waiting.length === 0) await new Promise<void>((r) => { push = () => r(); });
            const f = waiting.shift();
            if (!f) return;
            yield f;
          }
        } },
    };
  };
  const choosing: LiveKitSdk = { ...sdk, AudioStream: function (track: { stream: unknown }) { return track.stream; } as never };
  const tick = () => new Promise((r) => setTimeout(r, 5));
  const r = createLiveKitRoom({ sdk: choosing, url: 'ws://livekit:7880', token: 'tok' });
  const chose: string[] = [];
  await r.connect({ participantJoined: (p) => chose.push(`${p.identity} joined`), participantLeft: () => {}, disconnected: () => {},
    participantChose: (p, out) => chose.push(`${p.identity} ${out ? 'out' : 'in'}`),
    audio: (p) => heard.push(`${p.identity} ${p.source ?? 'mic'}`) });
  const on = (e: string, ...a: unknown[]) => lastRoom.handlers.get(e)(...a);

  const mic = pub(AUDIO, 2), screen = pub(AUDIO, 4), camera = pub(VIDEO, 1);
  const lin = { identity: 'g:1', name: 'Lin (guest)', attributes: { 'vexa.transcribe': 'off' },
    trackPublications: new Map([['m', mic], ['s', screen], ['c', camera]]) };
  on('pc', lin);
  on('tp', mic, lin); on('tp', screen, lin);
  check('someone who refused before joining: neither microphone nor shared screen is subscribed',
    mic.asked.length === 0 && screen.asked.length === 0);
  on('ts', liveTrack('early'), mic, lin);
  check('their track subscribed anyway is dropped at once', mic.asked.join() === 'false');

  on('pa', { 'vexa.transcribe': 'on' }, lin);
  check('they allow it: both are subscribed, the camera still is not',
    mic.asked.at(-1) === true && screen.asked.join() === 'true' && camera.asked.length === 0);
  const track = liveTrack('lin mic');
  on('ts', track, mic, lin);
  track.send(frame); await tick();
  check('and they are heard', heard.join() === 'g:1 mic', heard.join('|'));

  on('pa', { 'some.other': 'x' }, lin);
  check('another attribute changes nothing', mic.asked.at(-1) === true);
  on('pa', { 'vexa.transcribe': 'off' }, lin);
  track.send(frame); await tick();
  check('they refuse during the call: unsubscribed, the stream is stopped, a frame on its way is not passed on',
    mic.asked.at(-1) === false && screen.asked.at(-1) === false && cancelled.join() === 'lin mic' && heard.length === 1,
    JSON.stringify({ mic: mic.asked, screen: screen.asked, cancelled, heard }));
  const late = pub(AUDIO, 2);
  on('tp', late, lin);
  check('a microphone they publish again meanwhile is not subscribed', late.asked.length === 0);
  check('each choice is told once, the first before the join', chose.join() === 'u:7 joined,g:1 out,g:1 joined,g:1 in,g:1 out', chose.join());
  await r.disconnect();
}

{
  // Told to disconnect while the connect is still under way: the room is left once the connect ends.
  let leftConnected = 0;
  const slow = { ...sdk, Room: class {
    remoteParticipants = new Map<string, LkParticipant>();
    connected = false;
    on() { return this; }
    async connect() { await new Promise((r) => setTimeout(r, 3_000)); this.connected = true; }
    async disconnect() { if (this.connected) leftConnected++; }
  } as never };
  const early = createLiveKitRoom({ sdk: slow, url: 'ws://livekit:7880', token: 'tok' });
  const connecting = early.connect({ participantJoined() {}, participantLeft() {}, participantChose() {}, audio() {}, disconnected() {} });
  await new Promise((r) => setTimeout(r, 1_000));
  await early.disconnect();
  await connecting;
  check('a disconnect during the connect: the room is left once the connect ends', leftConnected === 1, String(leftConnected));
}

console.log(`\n${passed} passed, ${failed} failed`);
if (failed) process.exit(1);
