/** What the page's frames reach, with the gate open and closed. Run: npx tsx src/capture/tests/frame-intake.test.ts */
import { createRefusalGate } from '../../refusal/gate.js';
import { createFrameIntake } from '../frame-intake.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};

function harness(useMix: boolean) {
  const seen: unknown[] = [], gate = createRefusalGate();
  const intake = createFrameIntake({
    gate, useMix,
    observe: (pcm) => { seen.push(['loudness', pcm.length]); },
    tape: (channel, pcm, tsMs, name) => { seen.push(['tape', channel, name ?? null, pcm.length, tsMs]); },
    pipeline: {
      feedAudio: (channel, name, pcm, tsMs) => { seen.push(['lane', channel, name ?? null, pcm.length, tsMs]); },
      feedMixedAudio: (pcm, tsMs) => { seen.push(['mix', pcm.length, tsMs]); },
    },
  });
  return { seen, gate, intake };
}
{
  const h = harness(false);
  h.intake.onNamedAudio(2, 'Ada', [0.5, 0.25], 100);
  h.intake.onPerSpeakerAudio(3, [0.5], 101);
  const want = [['loudness', 2], ['tape', 2, 'Ada', 2, 100], ['lane', 2, 'Ada', 2, 100],
    ['loudness', 1], ['tape', 3, null, 1, 101], ['lane', 3, null, 1, 101]];
  check('open: loudness, then the tape, then the lane, with channel, name and time', JSON.stringify(h.seen) === JSON.stringify(want), JSON.stringify(h.seen));
}
{
  const h = harness(true);
  h.intake.onPerSpeakerAudio(0, [0.5], 100);
  check('one mix goes to the mixed lane', JSON.stringify(h.seen) === '[["loudness",1],["tape",0,null,1,100],["mix",1,100]]', JSON.stringify(h.seen));
}
for (const useMix of [false, true]) {
  const h = harness(useMix);
  h.gate.closeAll('participant_refused');
  h.intake.onPerSpeakerAudio(0, [0.5], 100);
  h.intake.onNamedAudio(1, 'Ada', [0.5], 100);
  check(`closed (${useMix ? 'mix' : 'channels'}): only the loudness is read; no tape, no lane`, h.seen.every((s) => (s as unknown[])[0] === 'loudness'), JSON.stringify(h.seen));
}
{
  const h = harness(false), before = Date.now();
  h.intake.onPerSpeakerAudio(0, [0.5]);
  const at = (h.seen[1] as unknown[])[4] as number;
  check('a frame without a time gets the time it arrived', at >= before && at <= Date.now());
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nframe intake: all passed');
