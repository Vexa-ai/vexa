/** A call that ends without a word logs one line of counts; a call with words logs nothing. */
import assert from 'node:assert/strict';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import { EmptyTranscriptWatch } from '../empty-transcript.js';
import type { BotPipeline } from '../lane.js';

const lines: string[] = [];
const quietLane = (): BotPipeline => ({
  async start() {}, async stop() {}, feedAudio() {}, feedMixedAudio() {}, recordHint() {},
});
const sink: TranscriptSink = { async publish() {}, async retract() {} };
const row = (completed: boolean) =>
  ({ segment_id: 'r1', speaker: 'Someone', text: 'a private sentence', start: 0, end: 1, completed }) as never;
const second = new Float32Array(16_000);

async function call(steps: (watch: {
  lane: BotPipeline; sink: TranscriptSink; ask: (text: string | Error) => Promise<unknown>;
}) => Promise<void> | void): Promise<string[]> {
  lines.length = 0;
  const watch = new EmptyTranscriptWatch('teams', (line) => lines.push(line));
  const lane = watch.lane(quietLane());
  const ask = (text: string | Error) => watch.transcribe(async () => {
    if (text instanceof Error) throw text;
    return { text } as never;
  })(second).catch(() => undefined);
  await steps({ lane, sink: watch.sink(sink), ask });
  await lane.stop();
  await lane.stop();
  return [...lines];
}

const reasonOf = (said: string[]): string | undefined => /reason=(\S+)/.exec(said[0] ?? '')?.[1];

assert.equal(reasonOf(await call(() => {})), 'no-audio');
assert.equal(reasonOf(await call(({ lane }) => lane.feedMixedAudio(second, 0))), 'nothing-sent');
assert.equal(reasonOf(await call(async ({ lane, ask }) => { lane.feedAudio(0, 'Someone', second, 0); await ask(new Error('down')); })), 'no-answer');
assert.equal(reasonOf(await call(async ({ lane, ask }) => { lane.feedMixedAudio(second, 0); await ask(' '); })), 'nothing-recognised');

const lost = await call(async ({ lane, sink: out, ask }) => {
  lane.feedMixedAudio(second, 0);
  await ask('a private sentence');
  await out.publish(row(false));
});
assert.deepEqual(lost, ['[bot] call ended with no words: platform=teams reason=nothing-published audio_s=1 requests=1 answers=1 answers_with_words=1'],
  'one line however often the lane is stopped, and no text or name in it');

const retracted = await call(async ({ lane, sink: out, ask }) => {
  lane.feedMixedAudio(second, 0);
  await ask('a private sentence');
  await out.publish(row(true));
  await out.retract!(['r1']);
});
assert.equal(reasonOf(retracted), 'nothing-published', 'a row withdrawn does not count');

assert.deepEqual(await call(async ({ sink: out }) => { await out.publish(row(true)); }), [], 'a call with words says nothing');
console.log('empty-transcript: ok');
