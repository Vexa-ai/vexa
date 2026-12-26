/** Leaving one person out: which frames go on. Run: npx tsx src/refusal/tests/leave-one-out.test.ts */
import { createRefusalGate, type Frame, type RefusalGate } from '../gate.js';
import { createOnePersonFilter as filter } from '../leave-one-out.js';
import { describeLeftOut } from '../person-filter.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};
const loud = new Float32Array(160).fill(0.2), quiet = new Float32Array(160).fill(0.0005);

/** A meeting of 100 ms frames and 250 ms scans, from 0 to `endMs`. */
function play(opts: {
  lit: (t: number) => string[]; unnamed?: (t: number) => number; scans?: (t: number) => boolean;
  channels?: (t: number) => Record<number, Float32Array>; endMs?: number; tiles?: (t: number) => string[];
}): Frame[] {
  const passed: Frame[] = [];
  const gate = createRefusalGate({ onePersonAtATime: { filter } });
  gate.shown({ tMs: -250, lit: [], unnamed: 0, tiles: ['Ada', 'Bo'] });
  if (!gate.refuse('Bo', 0)) throw new Error('Bo is on the page');
  gate.onPass((f) => passed.push(f));
  for (let t = 0; t <= (opts.endMs ?? 6000); t += 50) {
    if (t % 250 === 0 && (opts.scans?.(t) ?? true)) gate.shown({ tMs: t, lit: opts.lit(t), unnamed: opts.unnamed?.(t) ?? 0, tiles: opts.tiles?.(t) ?? ['Ada', 'Bo'] });
    if (t % 100 === 0) {
      for (const [channel, pcm] of Object.entries(opts.channels?.(t) ?? { 0: loud })) {
        gate.offer({ channel: Number(channel), nameSource: 'inferred', pcm, tsMs: t });
      }
    }
  }
  return passed;
}
/** The page's own frames: 4096 samples, stamped when they are full, 256 ms after they began. */
const FULL_MS = 256;
const full = (channel: number, tsMs: number): Frame => ({ channel, nameSource: 'inferred', pcm: new Float32Array(4096).fill(0.2), tsMs });
const everyFrame = (channel: number, endMs: number): Frame[] =>
  Array.from({ length: Math.floor(endMs / FULL_MS) }, (_, i) => full(channel, (i + 1) * FULL_MS));

/** Frames in the order they are full, among scans. Whoever is said to refuse does so at `refuseAt`. */
function playFull(opts: { frames: Frame[]; lit: (t: number) => string[]; scanEvery?: number; refuseAt?: number; endMs?: number }) {
  const passed: Frame[] = [], { refuseAt = 0, scanEvery = 250, endMs = 6000 } = opts;
  const gate: RefusalGate = createRefusalGate({ onePersonAtATime: { filter } });
  const frames = [...opts.frames].sort((a, b) => a.tsMs - b.tsMs);
  gate.onPass((f) => passed.push(f));
  for (let t = -1000; t <= endMs; t++) {
    if (t % scanEvery === 0) gate.shown({ tMs: t, lit: opts.lit(t), unnamed: 0, tiles: ['Ada', 'Bo'] });
    if (t === refuseAt && !gate.refuse('Bo', t)) throw new Error('Bo is on the page');
    while (frames.length && frames[0].tsMs <= t) gate.offer(frames.shift()!);
  }
  return { passed: passed.filter((f) => f.tsMs > refuseAt), gate };
}
const times = (frames: Frame[]): string => frames.length ? `${frames[0].tsMs}..${frames.at(-1)!.tsMs}` : 'none';

{
  const f = play({ lit: () => ['Ada'] });
  check('somebody else speaking alone goes on, under the shown name', f.length > 40 && f.every((x) => x.name === 'Ada'), times(f));
  check('nothing goes on before scans surround it: the first one is at -250', f[0].tsMs === 600, times(f));
}
check('the person who refused never goes on', play({ lit: () => ['Bo'] }).length === 0);
check('however the name is written', play({ lit: () => ['  bO '] }).length === 0);
check('nobody shown: whose voice it is is not known, so it is dropped', play({ lit: () => [] }).length === 0);
check('two people shown: dropped', play({ lit: () => ['Ada', 'Bo'] }).length === 0);
check('two people of one name shown: dropped', play({ lit: () => ['Ada', 'Ada'] }).length === 0);
check('one shown whose name cannot be read: dropped', play({ lit: () => ['Ada'], unnamed: () => 1 }).length === 0);
{
  // The display follows the voice late: around a change nothing may pass on either side.
  const f = play({ lit: (t) => (t < 3000 ? ['Ada'] : ['Bo']) });
  check('from 750 ms before the change to the refusing person nothing goes on', f.length > 0 && f.at(-1)!.tsMs <= 2250, times(f));
  const g = play({ lit: (t) => (t < 3000 ? ['Bo'] : ['Ada']) });
  check('and back only 750 ms after they were last shown', g.length > 0 && g[0].tsMs >= 3500, times(g));
}
{
  const f = play({ lit: () => ['Ada'], channels: (t) => (t >= 3000 && t < 4000 ? { 0: loud, 1: loud } : { 0: loud }) });
  check('voices on two channels are two people, whoever is shown', !f.some((x) => x.tsMs >= 2250 && x.tsMs <= 4650) && f.some((x) => x.tsMs > 4650), times(f));
  const q = play({ lit: () => ['Ada'], channels: () => ({ 0: loud, 1: quiet }) });
  check('a channel too quiet to be heard is not passed on as the one shown', q.length > 0 && q.every((x) => x.channel === 0));
}
{
  const f = play({ lit: () => ['Ada'], scans: (t) => t < 2000 || t > 4000 });
  check('a hole in the scans proves nothing', !f.some((x) => x.tsMs > 1000 && x.tsMs < 4750), times(f.filter((x) => x.tsMs > 1000)));
}
{
  // Whoever refused has no tile, so nothing shows when they speak: the light on somebody else proves nothing.
  const without = { tiles: () => ['Ada'], lit: () => ['Ada'] };
  check('no tile: a loud voice on another channel does not pass as the quiet one shown', play({ ...without, channels: () => ({ 0: quiet, 1: loud }) }).length === 0);
  check('no tile: nor a voice that follows on the same channel while the light lingers', play(without).length === 0);
  const two = { lit: () => ['Ada'], tiles: () => ['Ada', 'Bo', 'bo'] };
  check('a second tile of the name: it may be a namesake\'s while the other is hidden, so nothing passes', play(two).every((x) => x.tsMs < 500));
  const f = play({ lit: () => ['Ada'], tiles: (t) => (t >= 2000 && t < 3000 ? ['Ada'] : ['Ada', ' bo']) });
  check('the tile gone for a while: nothing passes then, nor right before and after', !f.some((x) => x.tsMs > 1250 && x.tsMs < 3500) && f.some((x) => x.tsMs > 3750) && f.some((x) => x.tsMs < 1250), times(f));
}
{
  // A frame holds what was said in the 256 ms before its stamp, so 750 ms count from its beginning too.
  const { passed } = playFull({ frames: everyFrame(0, 6000), scanEvery: 50, lit: (t) => (t <= 3000 ? ['Bo'] : ['Ada']) });
  check('sound that began less than 750 ms after they were last shown does not go on',
    passed.length > 0 && passed.every((f) => f.tsMs - FULL_MS >= 3750), times(passed));
}
{
  // One frame of a second voice, begun at 2944 and full at 3200.
  const { passed } = playFull({ frames: [...everyFrame(0, 6000), full(1, 3200)], lit: () => ['Ada'] });
  const near = passed.filter((f) => f.tsMs + 750 >= 2944 && f.tsMs - FULL_MS - 750 <= 3200);
  check('a second voice counts from its beginning to its end', near.length === 0, times(near));
  check('and further away the first one goes on', passed.some((f) => f.tsMs < 2944) && passed.some((f) => f.tsMs > 4206), times(passed));
}
{
  const { passed } = playFull({ frames: [...everyFrame(0, 6000), full(1, 1990)], lit: () => ['Ada'], refuseAt: 2000 });
  check('a second voice from right before the refusal counts too', passed.length > 0 && passed.every((f) => f.tsMs - FULL_MS - 750 > 1990), times(passed));
}
{
  const frames = [...everyFrame(0, 6000), ...everyFrame(1, 6000).map((f) => ({ ...f, pcm: new Float32Array(4096) }))];
  const { passed, gate } = playFull({ frames, lit: (t) => (t <= 3000 ? ['Bo'] : ['Ada']) });
  const said = gate.leftOut()!, all = said.passed + said.undecided + Object.values(said.dropped).reduce((a, b) => a + b, 0);
  check('every second since the refusal is counted once', Math.abs(all - frames.length * 0.256) < 1e-6, JSON.stringify(said));
  check('by what became of it', Math.abs(said.passed - passed.length * 0.256) < 1e-6 && said.dropped.refused > 2 && said.dropped.unclear > 0
    && said.dropped.quiet > 0 && said.undecided > 0, JSON.stringify(said));
  check('this filter counts nothing beyond that', gate.measured() === undefined);
  gate.closeAll('participant_refused');
  check('closing the gate changes no count', JSON.stringify(gate.leftOut()) === JSON.stringify(said), JSON.stringify(gate.leftOut()));
  check('nobody is counted before anybody is out', createRefusalGate({ onePersonAtATime: { filter } }).leftOut() === undefined);
  check('the line at the end says seconds and reasons, and nothing of who',
    describeLeftOut({ passed: 12.34, dropped: { no_scans: 0, no_tile: 1, refused: 2, unclear: 3.06, quiet: 4 }, undecided: 0.5 })
      === '[bot] a participant was left out: since then passed=12.3s no_scans=0.0s no_tile=1.0s refused=2.0s unclear=3.1s quiet=4.0s undecided=0.5s');
}
{
  let told = 0;
  const dropped: string[] = [];
  const heard: string[] = [];
  const gate = createRefusalGate({ onePersonAtATime: { filter, dropped: (why) => dropped.push(why) } });
  gate.onPass((f) => heard.push(f.name ?? '?'));
  gate.onRefusal(() => { told++; });
  const offer = (tsMs: number): void => gate.offer({ channel: 0, name: 'Bo', nameSource: 'inferred', pcm: loud, tsMs });
  offer(0);
  check('while nobody is out a frame passes at once', heard.join() === 'Bo');
  check('before the page was ever scanned nobody can be left out', !gate.refuse('Bo', 0));
  gate.shown({ tMs: 0, lit: [], unnamed: 1, tiles: ['Bo', 'Unknown'] });
  check('nor somebody the page does not show, or without a name',
    !gate.refuse('Cy', 0) && !gate.refuse('', 0) && !gate.refuse('Unknown', 0) && gate.state === 'open' && told === 0);
  gate.shown({ tMs: 50, lit: [], unnamed: 0, tiles: ['Bo', 'Bo '] });
  check('nor one of two people of a name', !gate.refuse('Bo', 60) && told === 0);
  gate.shown({ tMs: 70, lit: [], unnamed: 0, tiles: ['Bo'] });
  check('nor by a scan long past', !gate.refuse('Bo', 5000));
  check('somebody with a tile can', gate.refuse('bo', 100) && told === 1);
  check('asking twice changes nothing', gate.refuse('Bo') && told === 1);
  check('they are out, and so is anybody without a name; the others are not',
    gate.isOut({ name: 'Bo' }) && gate.isOut({}) && gate.isOut({ channel: 0 }) && !gate.isOut({ name: 'Ada' }));
  offer(100); offer(2000);
  check('a dropped frame is told of, with the reason', dropped.join() === 'no_scans', dropped.join());
  gate.closeAll('participant_refused');
  for (let t = 2000; t < 5000; t += 250) gate.shown({ tMs: t, lit: ['Ada'], unnamed: 0, tiles: ['Ada', 'Bo'] });
  check('a closed gate lets no kept frame out', heard.length === 1);
}
check('a capture that cannot tell people apart leaves nobody out', (() => { const g = createRefusalGate(); g.shown({ tMs: 0, lit: [], unnamed: 0, tiles: ['Bo'] }); return !g.refuse('Bo', 0); })());
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nleave one out: all passed');
