/**
 * The mixed lane replaces a capture chain that stands still (#1394): the real bundle and the real
 * bridge over fake contexts. A chain whose contexts never start used to log "capture started" and
 * deliver no frame for the whole meeting, while the recording was fine.
 * Run: npx tsx src/capture/tests/mixed-restart.test.ts
 */
import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startCaptureBridge } from '../bridge.js';
import { createRefusalGate } from '../../refusal/gate.js';
import type { BotPipeline } from '../../transcription/lane.js';
import type { Invocation } from '../../config/index.js';

let failed = 0;
const check = (name: string, ok: boolean, detail = ''): void => { console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${detail}`}`); if (!ok) failed++; };

const BUNDLE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'dist', 'browser-utils.global.js');
if (!existsSync(BUNDLE)) { console.error(`❌ missing ${BUNDLE} — run the @vexa/bot build script first.`); process.exit(1); }

const g = globalThis as unknown as Record<string, any>;
const real = { setInterval: globalThis.setInterval, clearInterval: globalThis.clearInterval, performance: globalThis.performance, now: Date.now };
let clock = 0;
const intervals = new Map<number, { cb: () => void; ms: number; at: number }>();
let ids = 0;
g.setInterval = (cb: () => void, ms: number) => { intervals.set(++ids, { cb, ms, at: clock + ms }); return ids; };
g.clearInterval = (id: number) => { intervals.delete(id); };
const epoch = real.now();
Date.now = () => epoch + clock;
Object.defineProperty(globalThis, 'performance', { configurable: true, value: { now: () => clock, timeOrigin: epoch } });

/** The audio device. A context without `sinkId: none` needs it. */
let deviceAlive = false;
const contexts: FakeAudioContext[] = [];
class FakeAudioContext {
  destination = {}; currentTime = 0; closed = false; processors: any[] = []; connected: string[] = []; broken = false;
  readonly deviceless: boolean; readonly sampleRate: number;
  constructor(o: any = {}) { this.deviceless = o.sinkId?.type === 'none'; this.sampleRate = o.sampleRate ?? 48000; contexts.push(this); }
  get runs(): boolean { return !this.closed && !this.broken && (this.deviceless || deviceAlive); }
  get state(): string { return this.closed ? 'closed' : this.runs ? 'running' : 'suspended'; }
  createMediaStreamDestination() { return { stream: new FakeMediaStream('mix') }; }
  createMediaStreamSource(s: any) { return { connect: () => { this.connected.push(s.id); } }; }
  createScriptProcessor() { const p = { onaudioprocess: null as any, connect() { /* */ }, disconnect() { /* */ } }; this.processors.push(p); return p; }
  resume() { return Promise.resolve(); }
  close() { this.closed = true; return Promise.resolve(); }
}
class FakeMediaStream {
  id: string;
  constructor(id: any = 'cloned') { this.id = typeof id === 'string' ? id : 'cloned'; }
  getAudioTracks() { return [{ id: `t-${this.id}`, readyState: 'live', muted: false, clone: () => ({ stop() { /* */ } }) }]; }
}
const element = { srcObject: null as any, error: null as unknown, paused: false, currentTime: 1, load() { this.error = null; this.currentTime = 0; }, play() { this.paused = false; if (this.device) this.currentTime = 1; return Promise.resolve(); }, device: true };
g.AudioContext = FakeAudioContext;
g.MediaStream = FakeMediaStream;
g.document = { body: {}, querySelector: () => null, querySelectorAll: (q: string) => (q === 'audio, video' ? [element] : []) };
g.MutationObserver = class { observe() { /* */ } disconnect() { /* */ } };
g.window = g;
const streams = [new FakeMediaStream('a'), new FakeMediaStream('b')];
element.srcObject = streams[0];
g.__vexaCapturedRemoteAudioStreams = streams;
new Function(readFileSync(BUNDLE, 'utf8'))();

const settle = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
/** `s` seconds of the page: contexts that run move on and call back, timers fire. */
const run = async (s: number) => {
  for (let i = 0; i < s * 4; i++) {
    clock += 250;
    const sound = new Float32Array(4096).fill(0.2);
    for (const c of contexts) if (c.runs) { c.currentTime += 0.25; for (const p of c.processors) p.onaudioprocess?.({ inputBuffer: { getChannelData: () => sound } }); }
    for (const t of [...intervals.values()]) if (clock >= t.at) { t.at += t.ms; t.cb(); }
    await settle();
  }
};

const logs: string[] = [];
let frames = 0;
let ready = 0;
const observations: any[] = [];
const page = {
  async exposeFunction(name: string, fn: any) {
    g[name] = name === '__vexaRemoteAudioReady' ? (...a: any[]) => { ready++; return fn(...a); } : fn;
  },
  async evaluate(fn: (a: never) => unknown, arg?: unknown) { return fn(arg as never); },
} as never;
const pipeline = {
  async start() { /* */ }, async stop() { /* */ }, feedAudio() { /* */ }, feedMixedAudio() { frames++; }, recordHint() { /* */ }, recordTransportEvent() { /* */ },
} as BotPipeline;
const telemetry = { captureFrame() { /* */ }, captureCsrc() { /* */ }, captureObservation: (o: any) => observations.push(o.observation) };

g.logBot = (m: string) => logs.push(m);
const inv = { platform: 'jitsi', botName: 'Vexa Bot', connectionId: 'test' } as unknown as Invocation;
const stop = await startCaptureBridge(page, inv, pipeline, createRefusalGate(), telemetry as never);
g.logBot = (m: string) => logs.push(m);
await settle();
/** Said when the mix destination is attached and again when capture starts over it. */
const readyAtStart = ready;
const stalls = () => observations.filter((o) => o.type === 'capture-stalled');
const capturing = () => contexts.filter((c) => c.sampleRate === 16000 && !c.closed);

check('the chain is made over every remote stream', contexts[0].connected.join() === 'a,b', contexts[0].connected.join());
await run(12);
check('contexts that never start are noticed and replaced within 12 s', stalls().length === 1 && contexts[0].closed, JSON.stringify(observations));
check('the stall is on the tape with the state of both contexts', stalls()[0]?.mixState === 'suspended' && stalls()[0]?.captureState === 'suspended' && stalls()[0]?.framesSeen === 0, JSON.stringify(stalls()[0]));
check('the new chain needs no output device and hears the same streams', capturing().length === 2 && capturing().every((c) => c.deviceless) && capturing()[0].connected.join() === 'a,b', JSON.stringify(capturing()));
check('frames reach the pipeline', frames > 0, String(frames));
check('recovery is reported, and the silence window starts again only then', observations.some((o) => o.type === 'capture-recovered') && ready === readyAtStart + 1, `ready=${ready}`);

const before = contexts.length;
await run(60);
check('a running chain is left alone', contexts.length === before && stalls().length === 1);

// The failure half way through a meeting: the running contexts die and the page's elements stop.
for (const c of capturing()) c.broken = true;
element.error = { code: 3 }; element.paused = true; element.device = false;
await run(14);
check('a new chain over dead playback is not called recovered', stalls().length === 2 && ready === readyAtStart + 1 && observations.filter((o) => o.type === 'capture-recovered').length === 1, `ready=${ready}`);
element.error = { code: 3 }; element.paused = true; element.device = true;
await run(6);
const heard = frames;
await run(2);
check('a chain that dies later is replaced too, and playback is started again', stalls().length === 2 && element.error === null && !element.paused && frames > heard && ready === readyAtStart + 2, JSON.stringify({ stalls: stalls().length, heard, frames, ready }));

streams.push(new FakeMediaStream('c'));
await run(3);
check('a late stream joins the new chain', capturing()[0].connected.join() === 'a,b,c', capturing()[0].connected.join());

await stop();
check('teardown closes every context', capturing().length === 0);

Date.now = real.now;
Object.defineProperty(globalThis, 'performance', { configurable: true, value: real.performance });
g.setInterval = real.setInterval; g.clearInterval = real.clearInterval;
if (failed) { console.error(`\n❌ mixed-capture-restart: ${failed} FAILED\n${logs.join('\n')}`); process.exit(1); }
console.log('\n✅ mixed-capture-restart: a mixed chain that stands still is replaced and frames flow again.');
process.exit(0);
