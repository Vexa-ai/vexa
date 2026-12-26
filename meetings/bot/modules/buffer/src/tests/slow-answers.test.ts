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
  const unsaid: number[][] = [];
  buffer.onAudioWithoutText = (_id, audio, startMs) => unsaid.push([startMs - START, startMs - START + audio.length]);
  buffer.onSegmentReady = (_id, _name, audio) => sent.push(audio.length);
  buffer.onSegmentConfirmed = (_id, _name, text, startMs, endMs) => said.push({ text, startMs, endMs });
  buffer.addSpeaker('a', 'A');
  let fed = 0;
  const feed = (audio: Float32Array) => {
    for (let i = 0; i < audio.length; i += 500) {
      const piece = audio.subarray(i, i + 500);
      buffer.feedAudio('a', piece, START + fed);
      now = fed += piece.length;
    }
  };
  const answer = (text: string, segments?: { text: string; start: number; end: number }[]) =>
    buffer.handleTranscriptionResult('a', text, segments?.at(-1)?.end, segments);
  const texts = () => said.map((s) => s.text);
  return { buffer, sent, said, unsaid, texts, feed, answer };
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
  answer('I can do that but only after lunch');
  assert.deepEqual(texts(), ['I can do that but only after lunch'], 'the answer to a request for the whole turn is final');
  assert.deepEqual(sent, [3000, 5000], 'and nothing is sent twice');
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
  const { buffer, said, unsaid, feed, answer } = open();
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  answer('I can do that');
  feed(speech(2000));
  await buffer.flushSpeaker('a', true);
  answer('');
  assert.deepEqual(said, [{ text: 'I can do that', startMs: START, endMs: START + 3000 }],
    'an empty last answer does not take back what was heard, and the text ends with the audio it heard');
  assert.deepEqual(unsaid, [[3000, 5000]], 'the audio after it is handed out as without text');
}
{
  const { buffer, said, unsaid, feed, answer } = open(4);
  const tick = () => (buffer as unknown as { trySubmit(id: string): Promise<void> }).trySubmit('a');
  feed(speech(5000));
  await buffer.requestTranscription('a', true);
  answer('');
  feed(speech(1000));
  await tick();
  assert.deepEqual(said, []);
  assert.deepEqual(unsaid, [[0, 5000]], 'a window at its longest that was answered with nothing is handed out as without text');
}
{
  const { buffer, said, unsaid, feed, answer } = open();
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  answer('I can do that');
  await buffer.requestTranscription('a', true);
  feed(speech(1000));
  answer('I can do that');
  assert.deepEqual(said, [{ text: 'I can do that', startMs: START, endMs: START + 3000 }], 'a confirmed text ends with the audio its answer heard');
  await buffer.flushSpeaker('a', true);
  answer('and more');
  assert.deepEqual(said[1], { text: 'and more', startMs: START + 3000, endMs: START + 4000 });
  assert.deepEqual(unsaid, []);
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
  const { buffer, sent, said, feed, answer } = open(30);
  const tick = () => (buffer as unknown as { trySubmit(id: string): Promise<void> }).trySubmit('a');
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  feed(speech(37_000));
  answer('first words');
  await tick();
  feed(speech(2000));
  await tick();
  assert.deepEqual(sent, [3000, 39_000], 'audio past the longest length that was never sent is sent, not dropped');
  answer('all the rest');
  await tick();
  assert.deepEqual(said.map((s) => [s.text, s.startMs - START, s.endMs - START]), [['first words', 0, 3000], ['all the rest', 3000, 42_000]]);
}
{
  const { buffer, sent, texts, feed, answer } = open(4);
  const tick = () => (buffer as unknown as { trySubmit(id: string): Promise<void> }).trySubmit('a');
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  answer('one. two', [{ text: 'one.', start: 0, end: 1 }, { text: 'two', start: 1, end: 3 }]);
  feed(speech(1000));
  await buffer.requestTranscription('a', true);
  feed(speech(3000));
  answer('one. two three', [{ text: 'one.', start: 0, end: 1 }, { text: 'two three', start: 1, end: 4 }]);
  assert.deepEqual(texts(), ['one.']);
  await tick();
  assert.deepEqual(sent, [3000, 4000, 6000], 'what stays after a confirmed beginning is sent, not dropped at the longest length');
}
{
  const { buffer, sent, said, feed, answer } = open(10);
  const tick = () => (buffer as unknown as { trySubmit(id: string): Promise<void> }).trySubmit('a');
  feed(speech(3000));
  await buffer.requestTranscription('a', true);
  answer('one');
  feed(speech(6000));
  await buffer.requestTranscription('a', true);
  answer('');
  feed(speech(2000));
  await tick();
  await tick();
  assert.deepEqual(said.map((s) => s.endMs - START), [3000], 'an answer stands only for the audio it heard');
  assert.deepEqual(sent, [3000, 9000, 8000], 'audio behind an empty answer is sent again');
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
