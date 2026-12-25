/**
 * Leaving one person out where each speaker has a track of their own: which tracks go on.
 *
 * A made-up meeting: who speaks when, on which channel, and what the page shows, which by default follows each speaker a
 * second late and stays on the last one. Run: npx tsx src/refusal/tests/leave-one-out-tracks.test.ts
 */
import { readFileSync } from 'node:fs';
import { createRefusalGate, type Frame } from '../gate.js';
import { createTrackPersonFilter, HOLD_MS } from '../leave-one-out-tracks.js';
import { describeLeftOut, type PersonFilter, type Why } from '../person-filter.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};
const STEP = 250;
const loud = new Float32Array(STEP * 16).fill(0.2);

interface Talk { ch: number; who: string; from: number; to: number }
interface World {
  talks: Talk[];
  endMs: number;
  /** What the active-speaker tile says at `t`; `usual` is what it would say by default. */
  light?: (t: number, usual: string | undefined) => string | undefined;
  tiles?: (t: number) => string[];
  scans?: (t: number) => boolean;
  /** Bo refuses at this moment; the filter only listens before it. */
  refuseAt?: number;
  during?: (t: number, filter: Required<PersonFilter>) => void;
}

function play(w: World) {
  const out = new Set<string>(), passed: Frame[] = [], dropped: Why[] = [];
  const filter = createTrackPersonFilter({ out, release: (f) => passed.push(f), dropped: (why) => dropped.push(why) });
  const refuseAt = w.refuseAt ?? 0;
  let usual: string | undefined;
  for (let t = 0; t <= w.endMs; t += STEP) {
    if (t >= refuseAt) out.add('bo');
    usual = w.talks.filter((k) => k.from <= t - 1000 && k.to >= t).sort((a, b) => a.from - b.from).at(-1)?.who ?? usual;
    const lit = w.light ? w.light(t, usual) : usual;
    if (w.scans?.(t) ?? true) {
      const tiles = (w.tiles?.(t) ?? ['Ada', 'Bo', 'Cy', 'Dee']).filter((n) => n !== lit);
      filter.scan({ tMs: t, lit: lit === undefined ? [] : [lit], unnamed: 0, tiles });
    }
    for (const k of w.talks) {
      if (t - STEP < k.from || t > k.to) continue;
      const frame: Frame = { channel: k.ch, nameSource: 'inferred', pcm: loud, tsMs: t - STEP };
      if (out.size) filter.hold(frame); else filter.hears(frame);
    }
    w.during?.(t, filter);
  }
  return { passed, dropped, filter, on: (ch: number) => passed.filter((f) => f.channel === ch) };
}

const CH: Record<string, number> = { Ada: 0, Cy: 1, Bo: 2, Dee: 3 };
const TURN = 8500;
/** When the n-th turn begins. */
const at = (n: number): number => 4000 + n * TURN;
/** One after another, 8 s each, half a second apart. */
const turns = (order: string, ch: Record<string, number> = CH): Talk[] =>
  order.split(' ').map((who, n) => ({ who, ch: ch[who], from: at(n), to: at(n) + 8000 }));
/** Which turns something of was passed on. */
const heardTurns = (frames: Frame[]): string => [...new Set(frames.map((f) => Math.floor((f.tsMs - 4000) / TURN)))].join();
const inTurn = (n: number) => (t: number): boolean => t >= at(n) && t < at(n) + TURN;

{
  const w = play({ talks: turns('Ada Cy Ada Cy Ada Cy Ada Cy'), endMs: at(9) });
  check('a track goes on from the third time the page turned to its owner, not before', heardTurns(w.on(0)) === '4,6' && w.on(0)[0].tsMs > at(4), heardTurns(w.on(0)));
  check('each track by itself, under its owner\'s name', heardTurns(w.on(1)) === '5,7' && w.on(1).every((f) => f.name === 'Cy') && w.on(0).every((f) => f.name === 'Ada'));
  check('once it is sure, from the first sample of a turn to the last', w.on(0).filter((f) => f.tsMs >= at(6)).length === 32, String(w.on(0).filter((f) => f.tsMs >= at(6)).length));
  const { passed, dropped } = w.filter.seconds();
  check('every second is counted, passed or dropped, with the reason', Math.abs(passed + dropped.not_sure! - 64) < 0.3 && dropped.refused! + dropped.unclear! + dropped.no_scans! === 0, JSON.stringify(w.filter.seconds()));
}
{
  const w = play({ talks: turns('Ada Cy Ada Cy Ada Cy Ada Bo Cy Ada'), endMs: at(11), refuseAt: at(6) - 250 });
  check('whoever was known before the refusal goes on at once', w.on(0)[0]?.tsMs === at(6), String(w.on(0)[0]?.tsMs));
  check('a refused person who speaks for the first time is never heard, and the others go on after', w.on(2).length === 0 && heardTurns(w.passed) === '6,8,9', heardTurns(w.passed));
}
{
  const known = 'Ada Cy Ada Cy Ada Cy';
  const stuck = play({ talks: turns(`${known} Bo Ada`), endMs: at(9), light: (t, u) => (t >= at(5) ? 'Cy' : u) });
  check('the page keeps showing somebody else while the refused person speaks: not a sample goes on', stuck.on(2).length === 0);
  check('a track that is sure needs no light: the display stuck on another does not stop it', heardTurns(stuck.on(0)).endsWith('7'), heardTurns(stuck.on(0)));
  const twice = play({ talks: turns(`${known} Bo Cy Bo Cy Ada`), endMs: at(12), light: (_t, u) => (u === 'Bo' ? 'Dee' : u) });
  check('the page turns twice to a silent person when the refused one speaks: still nothing', twice.on(2).length === 0);
  const nobody = play({ talks: turns(`${known} Bo Ada`), endMs: at(9), light: (t, u) => (t >= at(6) ? undefined : u) });
  check('nobody is shown (a shared screen): the known go on, the unknown do not', nobody.on(2).length === 0 && heardTurns(nobody.on(0)).endsWith('7'));
}
{
  const w = play({ talks: turns('Ada Cy Ada Cy Ada Cy Ada Cy Ada Cy Ada'), endMs: at(12), light: (t, u) => (inTurn(7)(t - 1000) ? 'Bo' : u) });
  check('the owner turns out wrong: nothing of that turn goes on, its beginning neither', heardTurns(w.on(1)) === '5', heardTurns(w.on(1)));
  check('and one right name does not bring it back', !w.on(1).some((f) => f.tsMs >= at(9)));
  check('the other track is not touched', heardTurns(w.on(0)) === '4,6,8,10', heardTurns(w.on(0)));
}
{
  const w = play({ talks: turns('Bo Ada Bo Ada Bo Ada Bo Ada Bo Ada Bo Ada'), endMs: at(13), light: (t, u) => (t >= at(6) && u === 'Bo' ? 'Dee' : u) });
  check('a track surely the refused person\'s stays out, whatever the page says later', w.on(2).length === 0 && w.dropped.includes('refused'));
}
{
  const both: Talk[] = [0, 1, 2, 3, 4].flatMap((n) => [{ who: 'Ada', ch: 0, from: at(n), to: at(n) + 5000 }, { who: 'Bo', ch: 2, from: at(n) + 250, to: at(n) + 5000 }]);
  const w = play({ talks: both, endMs: at(6), light: (t) => (t < 4000 ? undefined : (t - 5000) % TURN < 4000 ? 'Ada' : undefined) });
  check('two tracks beginning together prove nothing about either', w.passed.length === 0);
  const over = play({ talks: [...turns('Ada Cy Ada Cy Ada Cy Ada'), { who: 'Cy', ch: 1, from: at(6) + 2000, to: at(6) + 7000 }], endMs: at(9) });
  check('two known people speaking at once both go on', over.on(1).filter((f) => f.tsMs >= at(6)).length === 20 && over.on(0).filter((f) => f.tsMs >= at(6)).length === 32);
}
{
  // Cy starts over Ada, the refused person says a word as Ada ends, and the page rightly turns to Cy.
  const cycle = 30_000, start = (n: number): number => 5000 + n * cycle;
  const rounds = [0, 1, 2, 3, 4, 5, 6, 7];
  const talks: Talk[] = rounds.flatMap((n) => [
    { who: 'Ada', ch: 0, from: start(n), to: start(n) + 12_000 }, { who: 'Cy', ch: 1, from: start(n) + 8000, to: start(n) + 20_000 },
    { who: 'Bo', ch: 2, from: start(n) + 11_500, to: start(n) + 12_500 }]);
  const light = (t: number): string | undefined => (t < start(0) + 1000 ? undefined
    : (t - start(0)) % cycle >= 1000 && (t - start(0)) % cycle < 12_750 ? 'Ada' : 'Cy');
  const w = play({ talks, endMs: start(8), light });
  check('a word said while somebody unknown speaks on is not taken for theirs', w.on(2).length === 0, String(w.on(2).length));
  check('and the others are still told apart', w.on(0).length > 0 && w.on(0).every((f) => f.name === 'Ada'));
}
{
  // Bo is twice shown as Dee, then Dee is shown while that track is silent, then once more as before.
  const talks = turns('Bo Ada Bo Ada Cy Ada Bo Ada Bo Ada');
  const w = play({ talks, endMs: at(11), light: (_t, u) => (u === 'Bo' || u === 'Cy' ? 'Dee' : u) });
  check('a name shown while its track is silent is no longer that track\'s', w.on(2).length === 0, String(w.on(2).length));
}
{
  // The page turns to Dee because Dee speaks, and Dee's track is found only two seconds later.
  const late: Talk[] = [0, 1, 2, 3].flatMap((n) => [{ who: 'Bo', ch: 2, from: at(n), to: at(n) + 6000 }, { who: 'Dee', ch: 10 + n, from: at(n) + 2500, to: at(n) + 6000 }]);
  const w = play({ talks: late, endMs: at(6), light: (t) => (t >= 4000 && (t - 4500) % TURN < 5000 ? 'Dee' : undefined) });
  check('a track that shows up just after the light turned explains it', w.on(2).length === 0);
}
{
  const renamed = (t: number): string[] => (t < 30_000 ? ['Ada', 'Cy', 'Bo'] : ['Ada', 'Cy', 'Zed']);
  const w = play({ talks: turns('Ada Cy Ada Cy Zed Ada Zed Cy Zed Ada Zed', { ...CH, Zed: 2 }), endMs: at(12), tiles: renamed });
  check('the refused person under a new name is not taken for somebody new', w.on(2).length === 0);
  check('those seen beside the old name go on', w.on(0).length > 0);
  const joined = play({ talks: turns('Ada Cy Ada Cy Zed Ada Zed Cy Zed Ada Zed', { ...CH, Zed: 5 }), endMs: at(12), tiles: (t) => (t < 30_000 ? ['Ada', 'Cy', 'Bo'] : ['Ada', 'Cy', 'Bo', 'Zed']) });
  check('somebody who joins beside the refused person does go on', heardTurns(joined.on(5)) === '8,10', heardTurns(joined.on(5)));
}
{
  const two = 'Ada Cy Ada2 Cy Ada Cy Ada2 Cy Ada Cy Ada2 Cy Ada Cy Ada2';
  const talks = turns(two, { ...CH, Ada2: 7 }).map((k) => ({ ...k, who: k.who.replace('2', '') }));
  const w = play({ talks, endMs: at(16) });
  check('one name on two tracks in use: neither goes on', w.on(0).length + w.on(7).length === 0 && w.on(1).length > 0);
  const back = turns('Ada Cy Ada Cy Ada Cy Ada2 Cy Ada2 Cy Ada2 Cy Ada2', { ...CH, Ada2: 7 }).map((k) => ({ ...k, who: k.who.replace('2', '') }));
  const r = play({ talks: back, endMs: at(14) });
  check('somebody who comes back on a new track earns it anew', heardTurns(r.on(7)) === '10,12', heardTurns(r.on(7)));
  const twins = play({ talks: turns('Ada Cy Ada Cy Ada Cy Ada'), endMs: at(8), tiles: () => ['Ada', 'Cy', 'Cy', 'Bo'] });
  check('two people of one name on the page: neither is ever sure, the others are', twins.on(0).length > 0 && twins.on(1).length === 0);
}
{
  const talks = turns('Ada Cy Ada Cy Ada Cy Ada Cy Ada');
  const w = play({ talks, endMs: at(10), scans: (t) => !inTurn(6)(t) });
  check('nobody watches the page: nothing goes on, sure or not', !w.on(0).some((f) => f.tsMs >= at(6) && f.tsMs < at(7)) && w.dropped.includes('no_scans'));
  check('and the known go on when it is watched again', heardTurns(w.on(0)).endsWith('8'), heardTurns(w.on(0)));
}
{
  const w = play({ talks: turns('Ada Cy Ada Cy Ada Cy Bo Ada'), endMs: at(9), light: (t, u) => (t >= at(6) + 1000 ? 'Bo' : u) });
  check('the light stays on the refused person who is silent: nobody can be sure of another voice', !w.on(0).some((f) => f.tsMs >= at(7)) && w.dropped.includes('unclear'));
}
{
  const w = play({ talks: turns('Ada Cy Ada Cy Ada Cy Ada'), endMs: at(8), during: (t, f) => { if (t === at(6) - 250) f.restarted(); } });
  check('a capture that starts anew knows no track', !w.on(0).some((f) => f.tsMs >= at(6)));
}
{
  const dropped: Why[] = [];
  const f = createTrackPersonFilter({ out: new Set(['bo']), release: () => { throw new Error('nothing may pass'); }, dropped: (why) => dropped.push(why) });
  f.hold({ channel: 0, nameSource: 'inferred', pcm: loud, tsMs: 1000 });
  f.tick(1000 + HOLD_MS);
  check('sound is kept while it may still be decided', dropped.length === 0);
  f.tick(1000 + HOLD_MS + 2001);
  check('and dropped when nothing decides it', dropped.join() === 'no_scans', dropped.join());
  f.hold({ channel: 0, nameSource: 'inferred', pcm: loud, tsMs: 8000 });
  f.forget();
  f.tick(60_000);
  check('what was forgotten is gone without a word, and counted as undecided', dropped.length === 1 && f.seconds().undecided === 0.25);
}
{
  const f = createTrackPersonFilter({ out: new Set(), release: () => {} });
  check('before the page was ever read nobody can be told apart', !f.sees('bo', 0));
  f.scan({ tMs: 0, lit: ['Bo'], unnamed: 0, tiles: ['Ada', ' bO ', 'Cy', 'Cy'] });
  check('one participant of that name: the active-speaker tile is a second picture', f.sees('bo', 100));
  check('two of one name, none, or no name: cannot', !f.sees('cy', 100) && !f.sees('dee', 100) && !f.sees('', 100));
  check('nor by a scan long past', !f.sees('bo', 5000));
  f.scan({ tMs: 250, lit: ['Bo'], unnamed: 0, tiles: ['Ada'] });
  check('shown only as the active speaker is shown too', f.sees('bo', 300));
}
{
  // The repository's schedule of a starved page: eight tracks that never fall silent, 43% of their callbacks delivered.
  const fx = JSON.parse(readFileSync(new URL('../../capture/tests/fixtures/zoom-clock.json', import.meta.url), 'utf8'));
  const frameMs = fx.frameSamples / fx.sampleRate * 1000, everyMs = frameMs / fx.deliveredAudioRatio;
  const people = Array.from({ length: fx.tracks as number }, (_, i) => `P${i}`);
  const pcm = new Float32Array(fx.frameSamples).fill(fx.pcmAmplitude);
  let passed = 0, frames = 0;
  const f = createTrackPersonFilter({ out: new Set(['p7']), release: () => { passed++; } });
  let next = 0;
  for (let t = 0; t <= 120_000; t += STEP) {
    f.scan({ tMs: t, lit: [people[Math.floor(t / 10_000) % people.length]], unnamed: 0, tiles: people });
    for (; next + frameMs <= t; next += everyMs) for (const channel of people.keys()) { f.hold({ channel, nameSource: 'inferred', pcm, tsMs: next }); frames++; }
  }
  const { dropped } = f.seconds();
  check('tracks that never fall silent are never sure, however the light wanders', frames > 1000 && passed === 0 && dropped.not_sure! > 0, JSON.stringify(f.seconds()));
}
{
  const w = play({ talks: turns('Ada Cy Ada Cy Ada Cy Ada Cy'), endMs: at(9) });
  check('the counts of a measurement: every arrival, the tracks, and after how long each was sure',
    w.filter.measured() === '[bot] whose track is whose: arrivals=8 on_one_track=8 contrary=0 tracks=2 sure=2 sure_after=35.0s,35.0s', w.filter.measured());
  const wrong = play({ talks: turns('Ada Cy Ada Cy Ada Cy Ada Cy Ada'), endMs: at(10), light: (t, u) => (inTurn(7)(t - 1000) ? 'Bo' : u) });
  check('an arrival against the owner is counted, and no name is in the line', / contrary=1 /.test(wrong.filter.measured()) && !/\b(ada|bo|cy)\b/i.test(wrong.filter.measured()), wrong.filter.measured());
}
{
  // Through the gate, as the bot runs it. The page's usual naming puts Ada's name on Bo's track.
  const heard: Frame[] = [], reasons: Why[] = [];
  const gate = createRefusalGate({ waiting: true, onePersonAtATime: { filter: createTrackPersonFilter, dropped: (why) => reasons.push(why) } });
  gate.onPass((f) => heard.push(f));
  gate.captureRestarted();
  const talks = turns('Ada Bo Ada Bo Ada Bo Ada Bo Ada');
  let refused = false, opened = false;
  for (let t = 0; t <= at(10); t += STEP) {
    if (!opened && t >= at(5)) { gate.open(t); opened = true; }
    const lit = talks.filter((k) => k.from <= t - 1000).at(-1)?.who;
    gate.shown({ tMs: t, lit: lit ? [lit] : [], unnamed: 0, tiles: ['Ada', 'Bo'].filter((n) => n !== lit) });
    if (!refused && t >= at(6) - STEP) refused = gate.refuse('Bo', t);
    for (const k of talks) if (t - STEP >= k.from && t <= k.to) gate.offer({ channel: k.ch, name: 'Ada', nameSource: 'inferred', pcm: loud, tsMs: t - STEP });
    gate.tick(t);
  }
  const after = heard.filter((f) => f.tsMs >= at(6) - STEP);
  check('nothing passes while the gate waits', heard.every((f) => f.tsMs >= at(5)));
  check('what was seen and heard while it waited counts: the other person goes on at once', after[0]?.tsMs === at(6), String(after[0]?.tsMs));
  check('no sound of the refused track, whatever name the page put on it', refused && after.length > 0 && after.every((f) => f.channel === 0));
  check('the reason is told', reasons.length > 0 && reasons.every((why) => why === 'refused'), [...new Set(reasons)].join());
  check('the line at the end is the one of Google Meet', /^\[bot\] a participant was left out: since then passed=\d+\.\ds refused=\d+\.\ds not_sure=\d+\.\ds unclear=\d+\.\ds no_scans=\d+\.\ds undecided=\d+\.\ds$/.test(describeLeftOut(gate.leftOut()!)), describeLeftOut(gate.leftOut()!));
  const count = heard.length;
  gate.captureRestarted();
  gate.offer({ channel: 0, name: 'Ada', nameSource: 'inferred', pcm: loud, tsMs: at(10) });
  gate.tick(at(12));
  check('after a restart of the capture the channel is nobody\'s yet', heard.length === count);
  gate.closeAll('participant_refused');
  gate.tick(at(20));
  check('a closed gate lets nothing out with time', heard.length === count);
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nleave one out by track: all passed');
