/** What is left in a window after its confirmed audio is dropped, and when that was spoken. */
import assert from 'node:assert/strict';
import { appendAudio, dropConfirmedAudio, newSpeakerWindow, windowAudio } from '../speaker-window.js';

const RATE = 1000; // one sample is one millisecond
const audio = (ms: number, value = 0.1) => new Float32Array(ms).fill(value);

{
  const window = newSpeakerWindow('a', 'A', 0);
  appendAudio(window, audio(2000), 10_000, RATE, 0);
  appendAudio(window, audio(2000, 0.2), 12_000, RATE, 0);
  dropConfirmedAudio(window, RATE, 3);
  assert.equal(window.windowStartMs, 13_000, 'audio left over keeps the time it was spoken');
  assert.equal(windowAudio(window).length, 1000);
}
{
  const window = newSpeakerWindow('a', 'A', 0);
  appendAudio(window, audio(2000), 10_000, RATE, 0);
  appendAudio(window, audio(2000), 13_000, RATE, 0); // after a pause of a second
  dropConfirmedAudio(window, RATE, 2);
  assert.equal(window.windowStartMs, 13_000, 'a pause before the audio left over is counted');
}
{
  const window = newSpeakerWindow('a', 'A', 0);
  appendAudio(window, audio(2000), 10_000, RATE, 0);
  dropConfirmedAudio(window, RATE);
  assert.equal(window.windowStartMs, 12_000, 'an emptied window starts where its audio ended');
  assert.equal(window.totalSamples, 0);
  appendAudio(window, audio(500), undefined, RATE, 20_000);
  assert.equal(window.windowStartMs, 20_000, 'audio without a time starts now when nothing is held');
}
console.log('speaker-window: ok');
