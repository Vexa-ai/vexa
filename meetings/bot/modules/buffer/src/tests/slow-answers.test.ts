/**
 * Whisper answers late: a turn closes, or a window reaches its longest length, while audio is still held that no
 * answer covers. That audio must reach Whisper and its text must be published.
 */
import assert from 'node:assert/strict';
import { GmeetCompatibleBuffer } from '../gmeet-compatible-buffer.js';

const RATE = 1000; // one sample is one millisecond
const START = 100_000;
const speech = (ms: number) => new Float32Array(ms).fill(0.1);
const silence = (ms: number) => new Float32Array(ms);

function open(maxBufferDuration = 30) {
  let now = 0;
  const buffer = new GmeetCompatibleBuffer({ sampleRate: RATE, scheduleSubmissions: false, flushOnInputGap: false, maxBufferDuration, now: () => now });
  const sent: number[] = [];
  const said: { text: string; startMs: number; endMs: number }[] = [];
  buffer.onSegmentReady = (_id, _name, audio) => sent.push(audio.length);
  buffer.onSegmentConfirmed = (_id, _name, text, startMs, endMs) => said.push({ text, startMs, endMs });
  buffer.addSpeaker('a', 'A');
  let fed = 0;
  const feed = (audio: Float32Array) => { buffer.feedAudio('a', audio, START + fed); fed += audio.length; now = fed; };
  const answer = (text: string) => buffer.handleTranscriptionResult('a', text);
  const texts = () => said.map((s) => s.text);
  return { buffer, sent, said, texts, feed, answer };
}

{
  const { buffer, sent, texts, feed, answer } = open();
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  answer('I can do that');
  feed(speech(2000));
  await buffer.flushSpeaker('a', true);
  assert.deepEqual(texts(), [], 'an answer that did not hear the end is not the turn\'s text');
  assert.deepEqual(sent, [3000, 5000], 'the whole turn is sent once more');
  answer('I can do that but only after lunch');
  assert.deepEqual(texts(), ['I can do that but only after lunch']);
}
{
  const { buffer, sent, texts, feed, answer } = open();
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  answer('I can do that');
  feed(speech(2000));
  await buffer.requestTranscription('a', true);
  await buffer.flushSpeaker('a', true);
  assert.deepEqual(texts(), [], 'a turn that closes during a request waits for its answer');
  answer('I can do that but only after');
  assert.deepEqual(sent, [3000, 5000, 5000], 'then the whole turn is sent one last time');
  answer('I can do that but only after lunch');
  assert.deepEqual(texts(), ['I can do that but only after lunch']);
}
{
  const { buffer, sent, texts, feed, answer } = open();
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  feed(speech(2000));
  await buffer.flushSpeaker('a', true);
  answer('I can do that');
  assert.deepEqual(sent, [3000, 5000], 'audio that came after the request in flight is sent when it answers');
  answer('I can do that but only after lunch');
  assert.deepEqual(texts(), ['I can do that but only after lunch']);
}
{
  const { buffer, sent, texts, feed, answer } = open();
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  answer('I can do that');
  feed(silence(2000));
  await buffer.flushSpeaker('a', true);
  assert.deepEqual(texts(), ['I can do that'], 'silence at the end costs no request');
  assert.equal(sent.length, 1);
}
{
  const { buffer, texts, feed, answer } = open();
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  answer('I can do that');
  feed(speech(2000));
  await buffer.flushSpeaker('a', true);
  answer('');
  assert.deepEqual(texts(), ['I can do that'], 'an empty last answer does not take back what was heard');
}
{
  const { buffer, sent, said, feed, answer } = open(4);
  const tick = () => (buffer as unknown as { trySubmit(id: string): Promise<void> }).trySubmit('a');
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  feed(speech(2000));
  answer('first part');
  await tick();
  assert.deepEqual(said, [{ text: 'first part', startMs: START, endMs: START + 3000 }], 'a window at its longest closes only as far as it was heard');
  await tick();
  assert.deepEqual(sent, [3000, 2000], 'the rest is sent next');
}
{
  const { buffer, feed, answer } = open();
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  answer('I can do that');
  assert.deepEqual(buffer.unheardSpans(), []);
  feed(speech(2000));
  const [span] = buffer.unheardSpans();
  assert.deepEqual([span.startMs, span.endMs], [START + 3000, START + 5000], 'what no answer covers is known by its time');
}
console.log('slow-answers: ok');
