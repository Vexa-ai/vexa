/**
 * L2, through the real wirings: whatever ends a call, a voice note or a meeting backend, the bot is out and deaf before
 * it waits for the words the speech service owes; those words still arrive, and the end is stamped when it left.
 * The speech service here answers 5 s after the stop.
 *   npx tsx src/wiring/tests/stop-first.test.ts
 */
import '../../../scripts/test-clock.mjs';
import type { Invocation, LifecycleEvent } from '../../config/index.js';
import type { MeetingBackend } from '../../sources/port.js';
import type { CallRoom, CallRoomHandlers } from '../../orchestrator/call/index.js';
import { createLanguageControl } from '../../transcription/language.js';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/index.js';
import { createOrchestrator } from '../../orchestrator/index.js';
import { buildJoinEvidence } from '../../join/evidence.js';
import { wireBackendMeeting } from '../backend-meeting.js';
import { wireCall } from '../call.js';
import { wireVoiceNote } from '../voice-note.js';
import { encodeAudioFrame } from '@vexa/capture-codec';
import type { SessionParts, WiredSession } from '../session.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const tone = (n: number, i: number) => 0.3 * Math.sin((n + i * 320) / 8);

function world() {
  const words: number[] = [];
  let stopAt = Infinity;
  let deafAt = -1;
  let release: () => void = () => { /* */ };
  const stopped = new Promise<void>((r) => { release = r; });
  const parts = {
    plane: { acts: { subscribe: () => () => { /* */ } }, actAnswers: {}, alsoQuit() { /* */ }, redisSession: undefined },
    telemetry: { dropTapeUnlessOpen: () => {}, transcript: { publish: async () => { words.push(Date.now()); } },
      // The speech service answers only 5 s after the stop.
      tapTranscribe: () => async (pcm: Float32Array) => {
        await stopped; await sleep(Math.max(0, stopAt + 5_000 - Date.now()));
        return { text: 'one two three', language: 'en', duration: pcm.length / 16000,
          segments: [{ start: 0, end: pcm.length / 16000, text: 'one two three' }] };
      } },
    language: { control: createLanguageControl({}), onAct: async () => { /* */ } },
    health: { deafLane: { watch: (t: unknown) => t }, activity: createRemoteAudioActivityTap(), sttFaults: { record() { /* */ } },
      recordGap() { /* */ }, setEngine() { /* */ }, aloneness: { onAlone: () => () => { /* */ } }, aloneSilenceWindowMs: 60_000 },
  } as unknown as SessionParts;
  return {
    parts, words,
    stopping() { if (stopAt === Infinity) { stopAt = Date.now(); release(); } },
    deaf() { if (deafAt < 0) deafAt = Date.now(); },
    get stopAt() { return stopAt; }, get deafAt() { return deafAt; },
  };
}

async function drive(label: string, session: WiredSession, w: ReturnType<typeof world>, inv: Invocation,
  end: (run: ReturnType<typeof createOrchestrator>) => void, speak: () => void) {
  const events: Array<LifecycleEvent & { at: number }> = [];
  const run = createOrchestrator(inv, {
    lifecycle: { async emit(e: LifecycleEvent) { events.push({ ...e, at: Date.now() }); } },
    join: session.join, evidence: buildJoinEvidence, pipeline: session.pipeline, acts: session.acts,
    aloneness: session.aloneness, maxActiveMs: session.maxActiveMs, recording: session.recording,
  } as never);
  session.onReady?.(run as never);
  const done = run.run();
  await sleep(1_000);
  speak();
  await sleep(2_000);
  end(run);
  await done;
  const last = events[events.length - 1];
  const stamp = Date.parse(String(last.timestamp));
  check(`${label}: out and deaf at once, before it waits (${w.deafAt - w.stopAt} ms after the stop)`,
    w.deafAt >= 0 && w.deafAt - w.stopAt <= 1_000 && w.words.every((t) => t > w.deafAt), JSON.stringify({ deaf: w.deafAt, stop: w.stopAt, words: w.words }));
  check(`${label}: the words owed arrive`, w.words.length > 0 && w.words.every((t) => t >= w.stopAt + 5_000), JSON.stringify(w.words));
  check(`${label}: the end is stamped when it left`, last.status === 'completed' && Math.abs(stamp - w.deafAt) <= 1_000 && last.at - stamp >= 4_000,
    JSON.stringify({ status: last.status, stamp, deaf: w.deafAt, reported: last.at }));
}

// A call, through the real call wiring over an invented room.
async function call(label: string, how: 'api' | 'empty' | 'cap' | 'stop word') {
  const w = world();
  let h: CallRoomHandlers | undefined;
  const room: CallRoom = {
    async connect(handlers) { h = handlers; handlers.participantJoined({ identity: 'p1', name: 'Ada' }); },
    async disconnect() { w.stopping(); w.deaf(); },
  };
  const inv = { platform: 'call', meetingUrl: null, botName: 'Vexa', redisUrl: 'redis://test', connectionId: `call-${how}`,
    transcriptionServiceUrl: 'http://stt.test', nativeMeetingId: `call-${how}`,
    call: { url: 'wss://call.example.test', token: 't', room: 'r', maxDurationSec: how === 'cap' ? 6 : 3600, emptyGraceSec: 1 } } as unknown as Invocation;
  const session = await wireCall(inv, inv.call!, w.parts, room);
  await drive(label, session, w, inv, (run) => {
    if (how === 'api' || how === 'stop word') { w.stopping(); run.stop('stopped'); }
    else if (how === 'empty') { h!.participantLeft({ identity: 'p1', name: 'Ada', left: 'leave' }); setTimeout(() => w.stopping(), 1_000); }
    else setTimeout(() => w.stopping(), 3_000);
  }, () => {
    for (let i = 0; i < 100; i++) h!.audio({ identity: 'p1', name: 'Ada' }, { data: Int16Array.from({ length: 320 }, (_, n) => Math.round(tone(n, i) * 32767)), sampleRate: 16000, channels: 1 });
  });
}

// A voice note, through the real voice-note wiring over an invented stream that ends with its marker.
async function voiceNote() {
  const w = world();
  const frames: Array<{ id: string; message: Record<string, unknown> }> = [];
  for (let i = 0; i < 100; i++) {
    const pcm = Float32Array.from({ length: 320 }, (_, n) => tone(n, i));
    frames.push({ id: `1-${i}`, message: { f: Buffer.from(encodeAudioFrame(0, 1_000_000 + i * 20, pcm)) } });
  }
  let marker = false, quitAt = -1;
  const client = {
    async xReadBuffers(_key: string, afterId: string, blockMs: number) {
      const from = afterId === '0' || afterId === '0-0' ? 0 : frames.findIndex((f) => f.id === afterId) + 1;
      if (from < frames.length) return [{ name: 'k', messages: frames.slice(from, from + 64) }];
      if (marker) { w.deaf(); return [{ name: 'k', messages: [{ id: '2-0', message: { end: '1' } }] }]; }
      await sleep(Math.min(blockMs, 200));
      return null;
    },
    async quit() { quitAt = Date.now(); },
  };
  const inv = { platform: 'voice_note', meetingUrl: null, botName: 'Vexa', redisUrl: 'redis://test', connectionId: 'vn',
    transcriptionServiceUrl: 'http://stt.test', nativeMeetingId: 'vn',
    voiceNote: { audioStream: 'k', speakerName: 'Ada', maxDurationSec: 3600 } } as unknown as Invocation;
  const session = wireVoiceNote(inv, inv.voiceNote!, w.parts, client as never);
  await drive('voice note ended by its marker', session, w, inv, () => { w.stopping(); marker = true; }, () => { /* the stream holds it */ });
  check('voice note: its connection is closed before the report', quitAt >= 0, String(quitAt));
}

// Told to post a notice first, a backend cannot and stops itself: its pipeline still stops capture first and passes
// a stop's budget on.
{
  const w = world();
  let budgets: Array<number | undefined> = [];
  let captureStopped = 0;
  const backendImpl = {
    name: 'invented', sound: 'per_person', channelKey: (c: number) => `channel-${c}`,
    join: { async join() { return { outcome: 'admitted' }; }, onRemoval: () => () => { /* */ } },
    async startCapture() { return async () => { captureStopped++; }; },
  } as unknown as MeetingBackend;
  const inv = { platform: 'teams', meetingUrl: null, botName: 'Vexa', redisUrl: 'redis://test', connectionId: 'cnf',
    transcriptionServiceUrl: 'http://stt.test', nativeMeetingId: 'cnf', chatNoticeFirst: true } as Invocation;
  const session = wireBackendMeeting(inv, {}, w.parts, backendImpl);
  await session.pipeline.start();
  check('chat notice first: its pipeline stops capture first', typeof session.pipeline.stopCapture === 'function');
  await session.pipeline.stopCapture?.();
  check('chat notice first: and the capture is stopped by it', captureStopped === 1, String(captureStopped));
  const t0 = Date.now();
  await session.pipeline.stop(3_000);
  budgets = [Date.now() - t0];
  check('chat notice first: a stop keeps its budget', budgets[0]! <= 3_500, JSON.stringify(budgets));
}

await call('call stopped through the API', 'api');
await call('call ended by the stop word (a stop asked of the run)', 'stop word');
await call('call whose room emptied', 'empty');
await voiceNote();

console.log(failed ? `\n❌ ${failed} failed` : '\n✅ all passed');
process.exit(failed ? 1 : 0);
