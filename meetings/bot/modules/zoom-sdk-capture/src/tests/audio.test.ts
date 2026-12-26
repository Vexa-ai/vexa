/** Conversion to 16 kHz: the same samples however the input is cut into blocks, and nothing folded back into speech. */
import assert from 'node:assert/strict';
import { PcmDecimator } from '../index.js';
import { pcm } from './pcm.js';

const rms = (x: Float32Array) => Math.sqrt(x.slice(100).reduce((s, v) => s + v * v, 0) / (x.length - 100));

for (const rate of [32000, 48000]) {
  const input = pcm(rate, 1000);
  const whole = new PcmDecimator(rate).push(input);
  const split = new PcmDecimator(rate);
  const pieces = [...split.push(input.slice(0, 202)), ...split.push(input.slice(202))];
  assert.deepEqual(pieces, [...whole]);
  assert.equal(whole.length, 3200);
  assert.ok(rms(whole) > 0.4, 'a 1 kHz tone passes');
  assert.ok(rms(new PcmDecimator(rate).push(pcm(rate, 12000))) < 0.01, 'a 12 kHz tone is filtered out');
}
assert.throws(() => new PcmDecimator(44100), /unsupported_sample_rate/);
assert.throws(() => new PcmDecimator(32000).push(new Uint8Array(3)), /invalid_pcm/);
console.log('audio: 32 and 48 kHz, block continuity and anti-aliasing pass');
