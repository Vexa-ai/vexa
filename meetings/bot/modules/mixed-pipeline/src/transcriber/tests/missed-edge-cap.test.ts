/**
 * After a noisy stretch, the audible audio the lane waits for before it opens a turn itself stays bounded, so real
 * speech that follows still opens one.
 *
 * Run: npx tsx src/transcriber/tests/missed-edge-cap.test.ts
 */
import { MissedEdge } from '../missed-edge.js';
import { readLaneSettings } from '../settings.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

const settings = readLaneSettings({});
const edge = new MissedEdge(settings);
for (let i = 0; i < 20; i++) edge.wasNoise();
const needed = (edge as any).neededMs as number;
check('twenty turns of noise leave the wait at four times the setting', needed === 4 * settings.missedOpenMs, `${needed} ms`);

// Speech after the noisy stretch: four times the setting of audible audio opens a turn.
const FRAME = 1600;
let t = 0;
for (; t < 4 * settings.missedOpenMs + 100; t += 100) edge.hear(new Float32Array(FRAME).fill(0.2), t);
check('speech that follows still opens a turn', edge.due() !== null, `after ${t} ms`);

if (failed) { console.error(`\n❌ missed-edge-cap: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ missed-edge-cap: the wait for a missed edge is bounded');
process.exit(0);
