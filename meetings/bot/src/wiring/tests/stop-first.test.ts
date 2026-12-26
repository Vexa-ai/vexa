/**
 * L2, through the real wirings: whatever ends a call, a voice note or a meeting backend, the bot is out and deaf before
 * it waits for the words the speech service owes; those words still arrive, and the end is stamped when it left.
 * The speech service here answers 5 s after the stop.
 *   npx tsx src/wiring/tests/stop-first.test.ts
 */
import '../../../scripts/test-clock.mjs';
import type { Invocation, LifecycleEvent } from '../../config/index.js';
import type { BackendCapture, MeetingBackend } from '../../sources/port.js';
import type { CallRoom, CallRoomHandlers } from '../../orchestrator/call/index.js';
import { createLanguageControl } from '../../transcription/language.js';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/index.js';
import { createOrchestrator } from '../../orchestrator/index.js';
import { buildJoinEvidence } from '../../join/evidence.js';
import { installSignalHandlers } from '../../orchestrator/signals.js';
import { createRefusalGate } from '../../refusal/gate.js';
import { feedUntilRefused } from '../../refusal/after-refusal.js';
import { createLivePipeline } from '../../transcription/live-pipeline.js';
import { wireMeetingChat } from '../meeting-chat.js';
import { engineFor } from '../session.js';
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
  end: (run: ReturnType<typeof createOrchestrator>) => void, speak: () => void, wordsOwed = true, leftWithinMs = 1_000) {
  const events: Array<LifecycleEvent & { at: number }> = [];
  const run = createOrchestrator(inv, {
    lifecycle: { async emit(e: LifecycleEvent) { events.push({ ...e, at: Date.now() }); } },
    join: session.join, evidence: buildJoinEvidence, pipeline: session.pipeline, acts: session.acts,
    aloneness: session.aloneness, maxActiveMs: session.maxActiveMs, recording: session.recording,
  } as never);
  session.onReady?.(run as never);
  const done = run.run({ maxActiveMs: session.maxActiveMs });
  await sleep(1_000);
  speak();
  await sleep(2_000);
  end(run);
  // A run that never ends is a finding: it is reported, not waited out.
  const ended = await Promise.race([done.then(() => true), sleep(900_000).then(() => false)]);
  check(`${label}: the run ends`, ended);
  if (!ended) return;
  const last = events[events.length - 1];
  if (leftWithinMs > 1_000) check(`${label}: the report comes within ${leftWithinMs / 1000} s of the stop`, last.at - w.stopAt <= leftWithinMs, String(last.at - w.stopAt));
  const stamp = Date.parse(String(last.timestamp));
  check(`${label}: out and deaf at once, before it waits (${w.deafAt - w.stopAt} ms after the stop)`,
    w.deafAt >= 0 && w.deafAt - w.stopAt <= 1_000 && w.words.every((t) => t > w.deafAt), JSON.stringify({ deaf: w.deafAt, stop: w.stopAt, words: w.words }));
  if (wordsOwed) check(`${label}: the words owed arrive`, w.words.length > 0 && w.words.every((t) => t >= w.stopAt + 5_000), JSON.stringify(w.words));
  check(`${label}: the end is stamped when it left`, last.status === 'completed' && stamp >= w.deafAt - 1_000 && stamp - w.deafAt <= leftWithinMs && (leftWithinMs > 1_000 || last.at - stamp >= 4_000),
    JSON.stringify({ status: last.status, stamp, deaf: w.deafAt, reported: last.at }));
}

// A call, through the real call wiring over an invented room.
let exited = false;
async function call(label: string, how: 'api' | 'empty' | 'cap' | 'stop word' | 'signal' | 'signal only' | 'hung leave') {
  const w = world();
  // A watchdog stays armed after the run (orchestrator/signals.ts): only this case's own counts.
  let exitedHere = false;
  let releaseSignals: () => void = () => { /* */ };
  let h: CallRoomHandlers | undefined;
  const room: CallRoom = {
    async connect(handlers) { h = handlers; handlers.participantJoined({ identity: 'p1', name: 'Ada' }); },
    async disconnect() { w.stopping(); w.deaf(); if (how === 'hung leave') await new Promise(() => { /* never */ }); },
  };
  const inv = { platform: 'call', meetingUrl: null, botName: 'Vexa', redisUrl: 'redis://test', connectionId: `call-${how}`,
    transcriptionServiceUrl: 'http://stt.test', nativeMeetingId: `call-${how}`,
    call: { url: 'wss://call.example.test', token: 't', room: 'r', maxDurationSec: how === 'cap' ? 6 : 3600, emptyGraceSec: 1 } } as unknown as Invocation;
  const session = await wireCall(inv, inv.call!, w.parts, room);
  await drive(label, session, w, inv, (run) => {
    if (how === 'api' || how === 'stop word' || how === 'hung leave') { w.stopping(); run.stop('stopped'); }
    else if (how === 'signal only') {
      // Ended by a termination signal alone, through the bot's own signal handler.
      w.stopping();
      const handlers = new Map<string, () => void>();
      const proc = { on(e: string, h: () => void) { handlers.set(e, h); }, off() { /* */ }, exit() { exitedHere = true; } };
      releaseSignals = installSignalHandlers({ proc, stop: (r, endBy) => run.stop(r, endBy as never), graceMs: 28_000, log() { /* */ } });
      handlers.get('SIGTERM')?.();
    }
    else if (how === 'signal') {
      // A termination signal 1 s into the wait, through the bot's own signal handler.
      w.stopping(); run.stop('stopped');
      const handlers = new Map<string, () => void>();
      const proc = { on(e: string, h: () => void) { handlers.set(e, h); }, off() { /* */ }, exit() { exitedHere = true; } };
      setTimeout(() => { releaseSignals = installSignalHandlers({ proc, stop: (r, endBy) => run.stop(r, endBy as never), graceMs: 28_000, log() { /* */ } }); handlers.get('SIGTERM')?.(); }, 1_000);
    }
    else if (how === 'empty') { h!.participantLeft({ identity: 'p1', name: 'Ada', left: 'leave' }); setTimeout(() => w.stopping(), 1_000); }
    else setTimeout(() => w.stopping(), 3_000);
  }, () => {
    for (let i = 0; i < 100; i++) h!.audio({ identity: 'p1', name: 'Ada' }, { data: Int16Array.from({ length: 320 }, (_, n) => Math.round(tone(n, i) * 32767)), sampleRate: 16000, channels: 1 });
  }, true, how === 'hung leave' ? 9_000 : 1_000);
  exited = exitedHere;
  // The bot lets go of its signal handlers once the run is over (index.ts).
  releaseSignals();
}

// Stopped while the room is still connecting: once the connect ends, the room is left at once.
async function stopWhileConnecting() {
  const w = world();
  let connected = false, leftAfterConnect = 0;
  const room: CallRoom = {
    async connect(handlers) { await sleep(3_000); connected = true; handlers.participantJoined({ identity: 'p1', name: 'Ada' }); },
    async disconnect() { if (connected) leftAfterConnect++; },
  };
  const inv = { platform: 'call', meetingUrl: null, botName: 'Vexa', redisUrl: 'redis://test', connectionId: 'call-early',
    transcriptionServiceUrl: 'http://stt.test', nativeMeetingId: 'call-early',
    call: { url: 'wss://call.example.test', token: 't', room: 'r', maxDurationSec: 3600, emptyGraceSec: 1 } } as unknown as Invocation;
  const session = await wireCall(inv, inv.call!, w.parts, room);
  const run = createOrchestrator(inv, {
    lifecycle: { async emit() { /* */ } }, join: session.join, evidence: buildJoinEvidence, pipeline: session.pipeline,
    acts: session.acts, aloneness: session.aloneness,
  } as never);
  const done = run.run({ maxActiveMs: session.maxActiveMs });
  await sleep(1_000);
  run.stop('stopped');
  await Promise.race([done, sleep(900_000)]);
  await sleep(5_000);
  check('stopped while connecting: the room is left once the connect ends', leftAfterConnect >= 1, String(leftAfterConnect));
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

// A meeting backend, through the real wiring, stopped through the API.
async function backend(label: string, removedByHost = false, leaveThrows = false) {
  const w = world();
  let capture: BackendCapture | undefined;
  let remove: () => void = () => { /* */ };
  const backendImpl = {
    name: 'invented', sound: 'per_person', channelKey: (c: number) => `channel-${c}`,
    join: { async join() { return 'admitted'; }, onRemoval: (cb: () => void) => { remove = cb; return () => { /* */ }; },
      leave() { if (leaveThrows) throw new Error('leave failed at once'); return Promise.resolve(); }, async withdraw() { /* */ } },
    async startCapture(c: BackendCapture) { capture = c; return async () => { w.deaf(); }; },
  } as unknown as MeetingBackend;
  const inv = { platform: 'teams', meetingUrl: null, botName: 'Vexa', redisUrl: 'redis://test', connectionId: label,
    transcriptionServiceUrl: 'http://stt.test', nativeMeetingId: label } as Invocation;
  const session = wireBackendMeeting(inv, {}, w.parts, backendImpl);
  await drive(label, session, w, inv, (run) => { w.stopping(); if (removedByHost) remove(); else run.stop('stopped'); }, () => {
    capture!.person({ channel: 1, key: 'person-a', name: 'Ada' });
    for (let i = 0; i < 100; i++) capture!.audio(1, undefined, Float32Array.from({ length: 320 }, (_, n) => tone(n, i)), 1_000_000 + i * 20);
  });
}

// The meeting's real chat reader (wiring/meeting-chat.ts) over a capture and the real lane, as the browser meeting puts
// them together (wiring/browser-meeting.ts:91-104, 196) without its page: a line in the chat ends the meeting.
async function chatStop(label: string, line: string) {
  const w = world();
  const inv = { platform: 'google_meet', meetingUrl: 'https://meet.example.test/x', botName: 'Vexa', redisUrl: 'redis://test',
    connectionId: `chat-${line}`, transcriptionServiceUrl: 'http://stt.test', nativeMeetingId: `chat-${line}`,
    chatStopWords: ['stop vexa'], chatLeaveOutWords: ['leave me out'] } as unknown as Invocation;
  const gate = createRefusalGate();
  gate.open();
  const engine = engineFor(inv, w.parts, { gate });
  feedUntilRefused(gate, engine);
  const chat = wireMeetingChat(inv, w.parts.telemetry.transcript, { send: async () => ({ sent: true }) } as never, gate);
  let leftAt = -1;
  const session = {
    join: { async join(report: (s: string) => Promise<void>) { await report('active'); chat.letIn(); return 'admitted'; },
      onRemoval: () => () => { /* */ }, async leave() { leftAt = Date.now(); }, async withdraw() { /* */ } },
    pipeline: createLivePipeline({ startCapture: async () => async () => { w.deaf(); }, engine, onFault() { /* */ } }),
    acts: { subscribe: () => () => { /* */ } }, aloneness: { onAlone: () => () => { /* */ } }, maxActiveMs: 0,
    onReady(run: never) { chat.onReady(run); },
  } as unknown as WiredSession;
  // What a refusal closes is not kept: words owed after it are not asked for, so none are counted here.
  await drive(label, session, w, inv, () => { w.stopping(); chat.onLine('Bob', line); }, () => {
    for (let i = 0; i < 100; i++) gate.offer({ channel: 1, name: 'Ada', nameSource: 'platform', key: 'ada', pcm: Float32Array.from({ length: 320 }, (_, n) => tone(n, i)), tsMs: Date.now() + i * 20 });
  }, false);
  check(`${label}: the bot left the meeting at once`, leftAt >= 0 && leftAt - w.stopAt <= 1_000, JSON.stringify({ leftAt, stop: w.stopAt }));
  check(`${label}: the chat closed the gate`, gate.state === 'closed', gate.state);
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
await call('call at its time cap', 'cap');
await call('call ended by a termination signal alone', 'signal only');
check('the signal alone: the run ended before its watchdog', !exited);
await call('call whose room never confirms the leave (stamped when the leave bound ran out)', 'hung leave');
await stopWhileConnecting();
await call('call stopped through the API, then a termination signal during the wait', 'signal');
check('the signal: the run ended before its watchdog', !exited);
await voiceNote();
await backend('meeting backend stopped through the API');
await backend('meeting backend whose host removed the bot', true);
await backend('meeting backend whose leave throws at once', false, true);
await chatStop('a stop word', 'stop vexa');
await chatStop('a participant who says no and cannot be left out', 'leave me out');

console.log(failed ? `\n❌ ${failed} failed` : '\n✅ all passed');
process.exit(failed ? 1 : 0);
