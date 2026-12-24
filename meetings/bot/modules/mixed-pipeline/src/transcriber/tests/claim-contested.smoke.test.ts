/**
 * A turn that closed without a name while tiles were lit is claimed by the evidence, not by whichever hint
 * comes next. On Teams a tile lights on noise: someone typing sends hints all the time and would win every such
 * turn. The turn takes the name lit for most of it; when two were lit alike it stays "Speaker".
 *
 * `claim.smoke.test.ts` covers the turn no tile was lit over.
 */
import '../../../../../scripts/test-clock.mjs';
import { ChunkedTranscriber, type BoundarySource } from '../../index.js';
import type { BoundaryEvent } from '../../turns/index.js';

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

/** Run one turn over [1000, 3000] with the given hints, then fire `claimant`'s hint at 7000
 *  (past the window-match reach, inside the claim window). Returns the renames that resulted. */
async function runTurn(during: { name: string; tMs: number; isEnd?: boolean }[], claimant: string):
    Promise<{ renames: { speaker: string }[]; finalNames: string[] }> {
  const renames: { speaker: string }[] = [];
  const published: string[] = [];
  let emit!: (ev: BoundaryEvent) => void;
  const tc = await ChunkedTranscriber.create({
    language: 'en',
    transcribe: async () => ({
      text: 'hello world this is a test', language: 'en', language_probability: 0.99, duration: 2,
      segments: [{ text: 'hello world this is a test', start: 0, end: 2, no_speech_prob: 0.01, avg_logprob: -0.2, compression_ratio: 1.1 } as any],
    }),
    publish: (speaker) => { published.push(speaker); }, publishPending: () => {}, clearPending: () => {},
    rename: (_o, newS) => { renames.push({ speaker: newS }); published.push(newS); },
    makeSegmenter: async (onBoundary): Promise<BoundarySource> => { emit = onBoundary; return { appendFrame: async () => {}, reset: () => {} }; },
    log: () => {},
  });
  const frame = new Float32Array(1600).fill(0.05);
  for (let t = 1000; t < 3000; t += 100) tc.feedAudio(frame, t);
  emit({ tMs: 1000, kind: 'silence→speaker', confidence: 0.9 });
  for (const h of during) tc.recordHint(h.name, 'dom-active', h.tMs, h.isEnd);
  await sleep(40);
  emit({ tMs: 3000, kind: 'speaker→silence', confidence: 0.9 });
  await sleep(60);
  tc.recordHint(claimant, 'dom-active', 7000);
  await sleep(40);
  await tc.dispose();
  return { renames, finalNames: [...new Set(published)] };
}

async function main(): Promise<void> {
  // ── BOTH tiles lit through the turn (Nora typing while Paul speaks). Neither holds a
  // plurality, so no name may be claimed — the turn stays provisional.
  {
    const { renames } = await runTurn([
      { name: 'Paul', tMs: 1000 }, { name: 'Nora', tMs: 1000 },
      { name: 'Paul', tMs: 2000 }, { name: 'Nora', tMs: 2000 },
      { name: 'Paul', tMs: 3000, isEnd: true }, { name: 'Nora', tMs: 3000, isEnd: true },
    ], 'Nora');
    check('two tiles lit through the turn → NOT claimed by whoever fired next',
      renames.length === 0, JSON.stringify(renames));
  }

  // ── One tile dominant during the turn, and the OTHER name's hint fires afterwards. The claim
  // must follow the evidence (Paul), not the trigger (Nora).
  {
    const { finalNames } = await runTurn([
      { name: 'Paul', tMs: 1000 }, { name: 'Paul', tMs: 2000 }, { name: 'Paul', tMs: 3000, isEnd: true },
    ], 'Nora');
    check('a turn the record says was Paul never ends up under the firing hint (Nora)',
      finalNames.includes('Paul') && !finalNames.includes('Nora'), JSON.stringify(finalNames));
  }
}

void main().then(() => {
  if (failed) { console.error(`\n❌ claim-contested: ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ claim-contested: the late-box claim follows the accumulated hint record; a contested turn stays unknown.');
}).catch((e) => { console.error('❌ claim-contested —', e?.message || e); process.exit(1); });
