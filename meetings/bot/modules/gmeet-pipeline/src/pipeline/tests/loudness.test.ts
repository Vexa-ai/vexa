/**
 * The coverage line says how loud the audio was: the loudest frame captured, and the loudest window skipped
 * as holding no speech. A quiet microphone and a lane that skips speech can then be told apart afterwards.
 *   npx tsx src/pipeline/tests/loudness.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { createGmeetPipeline, formatCoverage } from '../../index.js';
import { setLogger } from '../../log.js';

setLogger(() => {});
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const SR = 16000, FRAME = 4096;
/** A frame whose RMS is exactly `level`. */
const frame = (level: number) => Float32Array.from({ length: FRAME }, (_, k) => (k % 2 ? level : -level));

/** Three seconds at each of the levels, each on a channel of its own. */
async function coverageOf(levels: number[]) {
  let requests = 0;
  const pipe = createGmeetPipeline({
    transcribe: async (pcm) => { requests++; return { text: 'good morning everyone', language: 'en', duration: pcm.length / SR, segments: [] }; },
    sink: { segment() {}, draft() {}, finalize() {} },
    coverageLogIntervalMs: 0, config: { submitInterval: 0.05 },
  });
  for (let n = 0; n < Math.round((3 * SR) / FRAME); n++) {
    levels.forEach((level, channel) => pipe.feedAudio(channel, `Speaker ${channel}`, frame(level), 1_800_000_000_000 + (n * FRAME * 1000) / SR));
    await new Promise((r) => setTimeout(r, 15));
  }
  await pipe.dispose();
  return { c: pipe.coverage(), line: formatCoverage(pipe.coverage()), requests };
}

{
  const { c, line, requests } = await coverageOf([0.00123, 0.00061, 0.05]);
  check('the loudest frame is the loudest of all channels', c.loudestRms === 0.05, line);
  check('the loudest skipped window is the louder of the two skipped, to four decimals', c.loudestSkippedRms === 0.0012, line);
  check('the audio that was sent does not count as skipped', requests > 0 && c.submittedSec > 0 && c.noSpeechSec > 0, line);
  check('the line carries both', line.endsWith(' loudest=0.05 loudest_skipped=0.0012'), line);
}
{
  const { c, line, requests } = await coverageOf([0.001]);
  check('a quiet microphone: both numbers are its level, and nothing was sent', requests === 0 && c.loudestRms === 0.001 && c.loudestSkippedRms === 0.001, line);
}
{
  const { c, line } = await coverageOf([0.05]);
  check('nothing skipped: 0', c.loudestRms === 0.05 && c.loudestSkippedRms === 0, line);
}
{
  const { line } = await coverageOf([]);
  check('no audio: both are 0', line.endsWith(' loudest=0 loudest_skipped=0'), line);
}

console.log(failed === 0 ? '\n✅ loudness: all checks passed' : `\n❌ loudness: ${failed} check(s) failed`);
process.exit(failed === 0 ? 0 : 1);
