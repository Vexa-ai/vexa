/**
 * restart.smoke — a failed AudioContext or MediaRecorder must not end the recording in silence.
 *
 * Chromium reports "The AudioContext encountered an error from the audio device or the WebAudio
 * renderer" and renders nothing from then on. The recorder over that context then delivers no more
 * chunks, so the saved recording ended there while the meeting went on. The tap must notice (from the
 * event, or from a clock that stops), go on in a new part that continues the chunk sequence, and, when
 * it cannot, say on the final chunk since when nothing was recorded.
 */
(globalThis as any).btoa = (s: string) => Buffer.from(s, 'binary').toString('base64');

class FakeTrack { readyState: 'live' | 'ended' = 'live'; }
class FakeMediaStream {
  private static n = 0;
  id = `s${FakeMediaStream.n++}`;
  constructor(public tracks: FakeTrack[] = [], public ctx?: FakeAudioContext) {}
  getAudioTracks() { return this.tracks; }
}
(globalThis as any).MediaStream = FakeMediaStream;

const T0 = Date.now();
class FakeAudioContext {
  static all: FakeAudioContext[] = [];
  static refuse = false;
  state = 'running';
  frozenAt: number | null = null;
  sources = 0;
  private listeners: Array<() => void> = [];
  constructor(public options?: any) {
    if (FakeAudioContext.refuse) throw new Error('no audio device');
    FakeAudioContext.all.push(this);
  }
  get currentTime() { return ((this.frozenAt ?? Date.now()) - T0) / 1000; }
  addEventListener(type: string, fn: () => void) { if (type === 'error') this.listeners.push(fn); }
  resume() { return Promise.resolve(); }
  close() { this.state = 'closed'; return Promise.resolve(); }
  createMediaStreamDestination() { return { stream: new FakeMediaStream([new FakeTrack()], this) }; }
  createMediaStreamSource() { this.sources++; return { connect() {}, disconnect() {} }; }
  freeze() { this.frozenAt = Date.now(); }
  error() { this.freeze(); for (const fn of this.listeners) fn(); }
}
(globalThis as any).AudioContext = FakeAudioContext;

class FakeBlob {
  constructor(private bytes: Uint8Array) {}
  get size() { return this.bytes.length; }
  async arrayBuffer() { return this.bytes.slice().buffer; }
}
class FakeMediaRecorder {
  static all: FakeMediaRecorder[] = [];
  static isTypeSupported(mime: string) { return mime === 'audio/webm;codecs=opus'; }
  onstart: (() => void) | null = null;
  ondataavailable: ((e: any) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: ((e: any) => void) | null = null;
  state: 'inactive' | 'recording' = 'inactive';
  mimeType: string;
  private timer: any;
  private first = true;
  constructor(private stream: FakeMediaStream, opts?: any) { this.mimeType = opts?.mimeType ?? ''; FakeMediaRecorder.all.push(this); }
  private emit() {
    if (this.stream.ctx?.frozenAt) return;         // no rendered audio: no data
    this.ondataavailable?.({ data: new FakeBlob(new Uint8Array(this.first ? [0x1a, 0x45, 0xdf, 0xa3, 1] : [0x1f, 0x43, 1])) });
    this.first = false;
  }
  start(ms: number) { this.state = 'recording'; this.timer = setInterval(() => this.emit(), ms); this.onstart?.(); }
  stop() { if (this.state === 'inactive') return; this.state = 'inactive'; clearInterval(this.timer); this.emit(); this.onstop?.(); }
  requestData() { this.emit(); }
}
(globalThis as any).MediaRecorder = FakeMediaRecorder;
const logs: string[] = [];
(globalThis as any).window = { logBot: (m: string) => { logs.push(m); }, MediaRecorder: FakeMediaRecorder };
const participant = new FakeMediaStream([new FakeTrack()]);
/** The page's element for the participant. `deviceDead` makes every attempt to play fail. */
const element = {
  srcObject: participant, error: null as unknown, paused: false, currentTime: 1, deviceDead: false, loads: 0,
  fail() { this.error = { code: 3 }; this.paused = true; this.currentTime = 0; },
  load() { this.loads++; this.error = null; },
  play() {
    // As in the browser: the element looks healthy at first, and fails a while later.
    if (this.deviceDead) { this.paused = false; this.currentTime = 0; setTimeout(() => { if (this.deviceDead) this.fail(); }, 1700); return Promise.resolve(); }
    this.paused = false; this.currentTime = 1; return Promise.resolve();
  },
};
(globalThis as any).document = { querySelectorAll: () => [element] };

import '../../../../scripts/test-clock.mjs';
import { createRecordingTap, type RecordingChunk } from '../index';

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const until = async (cond: () => boolean, ms = 9000) => { const t = Date.now(); while (!cond() && Date.now() - t < ms) await sleep(10); };
const isHeader = (c: RecordingChunk) => Buffer.from(c.base64, 'base64')[0] === 0x1a;
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const session = () => {
  Object.assign(element, { error: null, paused: false, currentTime: 1, deviceDead: false, loads: 0 });
  FakeAudioContext.all = []; FakeMediaRecorder.all = []; FakeAudioContext.refuse = false; logs.length = 0;
  const got: RecordingChunk[] = [];
  let started = 0;
  const tap = createRecordingTap({
    timesliceMs: 50, scanIntervalMs: 20, onStarted: () => { started++; },
    onChunk: async (c) => { got.push({ ...c, part: c.part && { ...c.part } }); return true; },
  });
  return { got, tap, started: () => started };
};
const shape = (got: RecordingChunk[]) => JSON.stringify(got.map((c) => [c.chunkSeq, c.isFinal, c.part?.firstSeq, c.stopped?.reason]));

async function main() {
  {
    const { got, tap, started } = session();
    await tap.start();
    await until(() => got.length >= 2);
    FakeAudioContext.all[0].error();
    const at = Date.now();
    const before = got.length;
    await until(() => got.length >= before + 3);
    await tap.stop();
    const after = got.filter((c) => c.part);
    check('error event: chunks go on', after.length >= 2, shape(got));
    check('error event: the sequence has no hole and no repeat', got.every((c, i) => c.chunkSeq === i), shape(got));
    check('error event: only the last chunk is final', got.filter((c) => c.isFinal).length === 1 && got.at(-1)!.isFinal, shape(got));
    const part = after[0]?.part;
    check('error event: the new part is described on its chunks',
      !!part && part.firstSeq === after[0].chunkSeq && part.reason === 'audio_context_error'
      && Math.abs(part.stoppedAtMs - at) < 100 && part.startedAtMs >= part.stoppedAtMs, JSON.stringify(part));
    check('error event: the new part starts with its own webm header', after.length > 0 && isHeader(after[0]));
    check('error event: the new context needs no output device and hears the participant',
      FakeAudioContext.all[1]?.options?.sinkId?.type === 'none' && FakeAudioContext.all[1].sources === 1);
    check('error event: the failed context is closed', FakeAudioContext.all[0].state === 'closed');
    check('the recording start is announced once', started() === 1, String(started()));
    check('a recovered recording does not end as stopped', got.at(-1)!.stopped === undefined);
  }
  {
    const { got, tap } = session();
    await tap.start();
    await until(() => got.length >= 1);
    FakeAudioContext.all[0].freeze();               // no event: the clock just stops
    const at = Date.now();
    await until(() => got.some((c) => !!c.part));
    await tap.stop();
    const part = got.find((c) => c.part)?.part;
    check('silent stall: noticed and restarted', !!part, shape(got));
    check('silent stall: the outage is dated from the last sign of life', !!part && Math.abs(part.stoppedAtMs - at) < 200, JSON.stringify({ part, at }));
  }
  {
    const { got, tap } = session();
    await tap.start();
    await until(() => got.length >= 1);
    FakeMediaRecorder.all[0].stop();                // the browser stops it (error, ended track)
    await until(() => got.some((c) => !!c.part));
    await tap.stop();
    check('recorder stopped by itself: no final chunk mid-meeting, recording goes on',
      got.filter((c) => c.isFinal).length === 1 && got.at(-1)!.isFinal && got.some((c) => c.part?.reason === 'recorder_stopped'), shape(got));
  }
  {
    const { got, tap } = session();
    await tap.start();
    await until(() => got.length >= 1);
    FakeAudioContext.refuse = true;
    FakeAudioContext.all[0].error();
    const at = Date.now();
    await sleep(700);
    const tries = logs.filter((l) => l.includes('attempt') && l.includes('failed')).length;
    check('cannot restart: keeps trying, with growing waits', tries >= 3 && tries <= 7, String(tries));
    await tap.stop();
    const fin = got.at(-1)!;
    check('cannot restart: the final chunk says since when nothing was recorded',
      fin.isFinal && fin.stopped?.reason === 'audio_context_error' && Math.abs(fin.stopped.atMs - at) < 100, JSON.stringify(fin));
    check('cannot restart: one final chunk, next in sequence', got.filter((c) => c.isFinal).length === 1 && got.every((c, i) => c.chunkSeq === i), shape(got));
  }
  {
    // The output device dies: contexts AND the page's elements fail. A recorder restarted over dead
    // elements would record silence and call it a recording.
    const { got, tap } = session();
    await tap.start();
    await until(() => got.length >= 1);
    element.deviceDead = true; element.fail();
    FakeAudioContext.all[0].error();
    const at = Date.now();
    await sleep(2500);
    check('dead playback: no part is recorded while the page hears nothing', got.every((c) => !c.part) && element.loads >= 1, shape(got));
    element.deviceDead = false;
    const back = Date.now();
    await until(() => got.some((c) => !!c.part));
    await tap.stop();
    const part = got.find((c) => c.part)?.part;
    check('dead playback: the elements are started again and the outage spans the whole silence',
      !!part && element.error === null && Math.abs(part.stoppedAtMs - at) < 200 && part.startedAtMs >= back, JSON.stringify({ part, at, back }));
  }
  {
    // Playback fails while the recorder's own context is fine (it may need no device).
    const { got, tap } = session();
    await tap.start();
    await until(() => got.length >= 1);
    element.fail();
    await until(() => got.some((c) => !!c.part));
    await tap.stop();
    check('failed playback alone is noticed', got.some((c) => c.part?.reason === 'audio_playback_error') && element.error === null, shape(got));
  }
  {
    const { got, tap } = session();
    await tap.start();
    await sleep(400);
    await tap.stop();
    check('a healthy recording is never restarted', FakeMediaRecorder.all.length === 1 && got.every((c) => !c.part && !c.stopped), shape(got));
  }
  if (failed) { console.log(`❌ FAIL — ${failed} check(s)\n${logs.join('\n')}`); process.exit(1); }
  console.log('✅ PASS — a failed context or recorder is replaced in a new part; an outage that lasts is reported on the final chunk');
  process.exit(0);
}
main().catch((e) => { console.error('❌ FAIL —', e?.stack || e); process.exit(1); });
