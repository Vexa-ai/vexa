/**
 * An answer speaks for the audio its request carried and for nothing after it. Frames keep arriving
 * while the service works; they stay buffered, are sent next, and are not inside the published times.
 *
 * Requests go out through the manager's own submit path and are answered by hand.
 *   npx tsx src/speaker-streams/tests/sent-window.test.ts
 */
import { SpeakerStreamManager, type SpeakerStreamManagerConfig } from '../manager.js';
import { setLogger } from '../../log.js';

setLogger(() => {});
let failed = 0;
const check = (name: string, cond: boolean, detail: unknown = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${JSON.stringify(detail)}`}`);
  if (!cond) failed++;
};
const SR = 16000, FRAME = 1600, T0 = 1_800_000_000_000, SID = 'ch-0:1';

function harness(config: SpeakerStreamManagerConfig) {
  const mgr = new SpeakerStreamManager({ confirmThreshold: 1, ...config });
  const sent: { id: number; sec: number }[] = [];
  const published: { text: string; start: number; end: number }[] = [];
  mgr.onSegmentReady = (_id, _name, audio, id) => { sent.push({ id, sec: audio.length / SR }); };
  mgr.onSegmentConfirmed = (_id, _name, text, start, end) => { published.push({ text, start: (start - T0) / 1000, end: (end - T0) / 1000 }); };
  mgr.addSpeaker(SID, 'Anna');
  let n = 0;
  const feed = (sec: number) => {
    for (let k = 0; k < Math.round(sec * SR / FRAME); k++, n++) {
      mgr.feedAudio(SID, Float32Array.from({ length: FRAME }, (_, i) => 0.1 * Math.sin(i / 7)), T0 + n * (FRAME / SR) * 1000);
    }
  };
  const skip = (sec: number) => { n += Math.round(sec * SR / FRAME); };
  const submit = () => (mgr as unknown as { trySubmit(id: string): Promise<void> }).trySubmit(SID);
  const answer = (i: number, text: string, end?: number) =>
    mgr.handleTranscriptionResult(SID, text, end, end === undefined ? undefined : [{ text, start: 0, end }], 'en', sent[i].id);
  return { mgr, sent, published, feed, skip, submit, answer };
}
const near = (a: number | undefined, b: number) => a !== undefined && Math.abs(a - b) < 0.01;

for (const callbackStampedFrames of [false, true]) {
  const by = callbackStampedFrames ? 'stamped frames' : 'plain frames';
  {
    const h = harness({ callbackStampedFrames });
    h.feed(3); await h.submit();
    h.feed(2);
    h.answer(0, 'the first three seconds');
    check(`${by}: an answer without a segment end is published with the end of the audio it was sent`, near(h.published[0]?.end, 3), h.published);
    check(`${by}: … and only that audio counts as transcribed`, h.mgr.coverage().transcribedSec === 3, h.mgr.coverage());
    await h.submit();
    check(`${by}: … and what arrived meanwhile is sent next`, near(h.sent[1]?.sec, 2), h.sent);
    check(`${by}: … from the time it was captured`, near((h.mgr.getBufferStartMs(SID) - T0) / 1000, 3), h.mgr.getBufferStartMs(SID) - T0);
    h.mgr.removeAll();
  }
  {
    const h = harness({ callbackStampedFrames });
    h.feed(3); await h.submit();
    h.feed(2);
    h.answer(0, 'a segment end past the audio', 3.6);
    check(`${by}: a segment end past the audio sent counts as its end`, near(h.published[0]?.end, 3), h.published);
    await h.submit();
    check(`${by}: … and nothing after it is skipped`, near(h.sent[1]?.sec, 2), h.sent);
    h.mgr.removeAll();
  }
  {
    const h = harness({ callbackStampedFrames });
    h.feed(3); await h.submit();
    h.feed(2);
    h.answer(0, 'two seconds and a pause', 2);
    check(`${by}: a segment that ends inside the audio sent is published with its own end`, near(h.published[0]?.end, 2), h.published);
    check(`${by}: … which is where the next window starts`, near((h.mgr.getBufferStartMs(SID) - T0) / 1000, 2), h.mgr.getBufferStartMs(SID) - T0);
    h.mgr.removeAll();
  }
  {
    // Agreement on a leading segment whose end the service put past the audio.
    const h = harness({ callbackStampedFrames, confirmThreshold: 2 });
    h.feed(2.5); await h.submit(); h.feed(0.5);
    h.mgr.handleTranscriptionResult(SID, 'one two three', 2.5, [{ text: 'one two', start: 0, end: 2 }, { text: 'three', start: 2, end: 2.5 }], 'en', h.sent[0].id);
    await h.submit(); h.feed(2);
    h.mgr.handleTranscriptionResult(SID, 'one two three four', 3.8, [{ text: 'one two', start: 0, end: 3.6 }, { text: 'three four', start: 3.6, end: 3.8 }], 'en', h.sent[1].id);
    check(`${by}: an agreed segment ends no later than the audio sent`, near(h.published[0]?.end, 3), h.published);
    check(`${by}: … and the next window starts there`, near((h.mgr.getBufferStartMs(SID) - T0) / 1000, 3), h.mgr.getBufferStartMs(SID) - T0);
    h.mgr.removeAll();
  }
}
{
  // A capture gap right after the audio sent belongs to neither side.
  const h = harness({ callbackStampedFrames: true });
  h.feed(3); await h.submit();
  h.skip(1); h.feed(2);
  h.answer(0, 'the first three seconds');
  check('stamped frames, a gap after the audio sent: the text ends before it and the next window starts after it',
    near(h.published[0]?.end, 3) && near((h.mgr.getBufferStartMs(SID) - T0) / 1000, 4), { published: h.published, next: h.mgr.getBufferStartMs(SID) - T0 });
  h.mgr.removeAll();
}
{
  // Drafts sent beside each other: the older answer covers less than the newest request.
  const h = harness({ confirmThreshold: 2, pipelineDrafts: true });
  h.feed(3); await h.submit();
  h.feed(2); await h.submit();
  h.answer(0, 'the first three seconds', 3);
  h.mgr.handleTranscriptionFault(SID, undefined, h.sent[1].id);
  await h.mgr.flushSpeaker(SID, true);
  check('a turn closed on an older answer sends the audio that answer did not cover', h.sent.length === 3 && near(h.sent[2].sec, 5), { sent: h.sent, published: h.published });
  h.mgr.removeAll();
}

if (failed) { console.error(`\n❌ sent-window: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ sent-window: an answer covers the audio it was sent, and what came after is sent next');
