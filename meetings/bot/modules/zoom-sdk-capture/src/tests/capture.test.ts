/**
 * One capture from start to stop: a channel per participant, the SDK's own times, a silence kept as a gap, the
 * bot's own audio left out, and the sink finalized once however capture ends.
 */
import assert from 'node:assert/strict';
import { decodeAudioFrame, encodeAudioFrame } from '@vexa/capture-codec';
import { createSdkCapture } from '../index.js';
import { pcm } from './pcm.js';

let receive: any;
let stops = 0;
let finalized = 0;
const output: any[] = [];
const states: string[] = [];
const runtime = {
  subscribe(cb: any) { receive = cb; return () => { receive = undefined; }; },
  async startCapture() {},
  async stopCapture() { stops++; },
};
const capture = createSdkCapture(
  runtime,
  { audioChunk: (c) => output.push(c), event() {}, finalize() { finalized++; } },
  { onState: (s) => states.push(s) },
);
await capture.start();

/** Ten milliseconds of one participant's audio. */
const frame = (userId: number, ts: number, more: object = {}) => receive({
  kind: 'audio', pcm: pcm(32000, 1000, 0.01), sampleRate: 32000, channels: 1, ts, userId, mode: 'per-participant', ...more,
});
for (const id of [44, 55, 44]) frame(id, 10000, { speakerName: `P${id}` });
assert.deepEqual(output.map((c) => c.speakerIndex), [1, 2, 1]);
assert.equal(output[0].speakerName, 'P44');
assert.equal(output[0].samples.length, 160);
assert.equal(output[2].ts - output[0].ts, 10);

frame(44, 20000);
assert.ok(output[3].ts > 19000, 'silence gap retained');
frame(66, 20000, { isSelf: true });
assert.equal(output.length, 4, "the bot's own audio is left out");

assert.deepEqual(states, ['receiving_audio']);
await capture.stop();
await capture.stop();
assert.equal(stops, 1);
assert.equal(finalized, 1);

// A chunk survives the capture wire format.
const first = output[0];
const decoded = decodeAudioFrame(encodeAudioFrame(first.speakerIndex, first.ts, first.samples, first.speakerName));
assert.ok(decoded);
assert.deepEqual(decoded.samples, first.samples);
assert.equal(decoded.speakerName, first.speakerName);
assert.equal(decoded.ts, first.ts);

// The SDK refuses to start: the reason reaches the caller and the sink is finalized once.
let finalizedAfterRefusal = 0;
const refused = createSdkCapture(
  { subscribe() { return () => {}; }, async startCapture() { throw Error('permission_timeout'); }, async stopCapture() {} },
  { audioChunk() {}, event() {}, finalize() { finalizedAfterRefusal++; } },
);
await assert.rejects(refused.start(), /permission_timeout/);
await refused.stop();
assert.equal(finalizedAfterRefusal, 1);
console.log('capture: channels, times, silence, self exclusion, stop, wire format and refused start pass');
