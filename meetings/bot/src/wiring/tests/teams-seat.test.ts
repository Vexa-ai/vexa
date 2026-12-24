/**
 * The move from the first page to the second, in order, with stand-ins for both pages: who leaves when, what is watched
 * and what is stopped; and the line a meeting ends with.
 * Run: tsx src/wiring/tests/teams-seat.test.ts
 */
import { mock } from 'node:test';
import type { Page } from '@vexa/remote-browser';
import { codecSeen, hearingLine, whyLeft } from '../../capture/teams-hearing.js';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/activity-tap.js';
import type { JoinDriver, JoinOutcome } from '../../orchestrator/ports.js';
import { createTeamsSeat } from '../teams-seat.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
const settle = async () => { for (let i = 0; i < 60; i++) await Promise.resolve(); };

function setup() {
  mock.timers.enable({ apis: ['Date', 'setInterval', 'setTimeout'], now: 1_000_000 });
  const events: string[] = [];
  const statuses: string[] = [];
  const activity = createRemoteAudioActivityTap();
  const crash: Record<string, () => void> = {}, removed: Record<string, () => void> = {};
  let answers = true;
  const page = (id: string): Page => ({ id, async close() { events.push(`${id}: closed`); }, on(_e: string, cb: () => void) { crash[id] = cb; }, whoami() { return id; },
    async bringToFront() { events.push(`${id}: to front`); } }) as unknown as Page;
  let answer!: (o: JoinOutcome) => void;
  const driver = (id: string): JoinDriver => ({
    async join(report) {
      events.push(`${id}: asks`);
      const o = await new Promise<JoinOutcome>((r) => { answer = r; });
      if (o === 'admitted') await report('active');
      return { outcome: o };
    },
    onRemoval(cb) { removed[id] = cb; events.push(`${id}: watched`); return () => events.push(`${id}: unwatched`); },
    async leave() { events.push(`${id}: leaves`); },
    async withdraw() { events.push(`${id}: gone`); if (!answers) await new Promise(() => {}); },
  });
  const seat = createTeamsSeat({
    waitMs: 45_000, first: page('one'), driver: driver('one'), openPage: async () => page('two'), driverFor: () => driver('two'),
    snapshot: () => activity.snapshot(), recorded: () => false, log: (m) => statuses.push(m) });
  const on = () => (seat.page as unknown as { whoami(): string }).whoami();
  // The page is asked who it is again at the stop: a part that was given the page in use would stop on the second.
  const part = (name: string) => async (given: Page) => {
    const who = () => (given as unknown as { whoami(): string }).whoami();
    events.push(`${who()}: ${name} on`);
    return async () => { events.push(`${who()}: ${name} off${seat.moving() ? ' (moving)' : ''}`); };
  };
  const seconds = async (n: number) => {
    for (let i = 0; i < n; i++) {
      activity.observeStreamPresence?.(0, false, 0); activity.observeRosterScan?.({ participants: 2, named: 2, selfSeen: true }); activity.observeOtherSpeaking?.();
      mock.timers.tick(1000); await settle();
    }
  };
  return { freeze() { answers = false; }, seat, events, statuses, activity, crash, removed, on, part, seconds, answer: async (o: JoinOutcome) => { answer(o); await settle(); } };
}

const main = async () => {
  {
    const s = setup();
    let ended = 0, crashes = 0;
    s.seat.onCrash(() => { crashes++; });
    s.activity.ready();
    const stopCapture = await s.seat.startCapture(s.part('capture'));
    const stopRecorder = await s.seat.startRecording(s.part('recorder'));
    const unwatch = s.seat.join.onRemoval(() => { ended++; });
    await s.seconds(50);
    check('while the second request waits, the first page stays in and listens', s.on() === 'one'
      && s.events.join() === 'one: capture on,one: recorder on,one: watched,two: asks', s.events);
    s.crash.two();
    check('a crash of the waiting page does not end the meeting', crashes === 0);
    await s.answer('admitted');
    check('let in: the first page is unwatched, stops and leaves before the second listens', s.events.slice(4).join()
      === 'one: unwatched,two: watched,one: recorder off (moving),one: capture off (moving),one: gone,two: capture on,two: recorder on', s.events.slice(4));
    check('the move is over once the second page records', !s.seat.moving());
    check('… what kept the page now works on the second', s.on() === 'two');
    s.removed.one(); s.crash.one();
    check('the first page’s own end is neither a removal nor a crash', ended === 0 && crashes === 0);
    s.removed.two(); s.crash.two();
    check('the second page’s is', ended === 1 && crashes === 1);
    await s.seconds(200);
    check('never asks a third time', s.events.filter((e) => e.endsWith('asks')).length === 1);
    unwatch(); await stopCapture(); await stopRecorder(); await s.seat.join.leave('done');
    check('the end works on the second page only', s.events.slice(-4).join() === 'two: unwatched,two: capture off,two: recorder off,two: leaves', s.events);
    check('the record: let in', s.seat.secondEntry()?.outcome === 'let_in', s.seat.secondEntry());
    mock.timers.reset();
  }
  {
    const s = setup();
    s.activity.ready();
    await s.seat.startCapture(s.part('capture'));
    s.seat.join.onRemoval(() => {});
    await s.seconds(50);
    await s.answer('timeout');
    check('the second lobby wait ran out: its page goes, the first stays seated and listening', s.on() === 'one'
      && s.events.slice(3).join() === 'two: gone,one: to front' && s.seat.secondEntry()?.outcome === 'second_lobby_timeout', s.events);
    mock.timers.reset();
  }
  {
    const s = setup();
    s.activity.ready();
    await s.seat.startCapture(s.part('capture'));
    const unwatch = s.seat.join.onRemoval(() => {});
    await s.seconds(50);
    unwatch();
    await s.answer('admitted');
    await s.seat.join.leave('stopped');
    check('the bot is stopped while the second request waits: no page is left behind', s.on() === 'one'
      && s.events.includes('two: gone') && s.events.at(-1) === 'one: leaves' && !s.events.includes('two: capture on')
      && s.seat.secondEntry()?.outcome === 'meeting_ended', s.events);
    mock.timers.reset();
  }
  {
    const s = setup();
    s.activity.ready();
    await s.seat.startCapture(async (page) => { await s.part('capture')(page); return () => new Promise<void>(() => {}); });
    await s.seat.startRecording(s.part('recorder'));
    s.seat.join.onRemoval(() => {});
    await s.seconds(50);
    s.freeze();
    await s.answer('admitted');
    check('a first page that no longer answers is waited for', !s.events.includes('one: gone') && s.seat.moving(), s.events);
    mock.timers.tick(3000); await settle();
    check('… but not for long: the second page listens', s.events.slice(-2).join() === 'one: gone,two: capture on' && s.seat.moving(), s.events);
    mock.timers.tick(15_000); await settle();
    check('… and records, once the first page is closed', s.events.slice(-2).join() === 'one: closed,two: recorder on' && !s.seat.moving(), s.events);
    mock.timers.reset();
  }

  // ── the line ──
  const codec = codecSeen('teams-codec', { verdict: 'decoding', guard: { configsSeen: 2, configsRewritten: 1, disabled: [{ path: 'x' }] } });
  check('the codec watch is read', codec?.codec === 'decoding' && codec.configs_seen === 2 && codec.configs_rewritten === 1, codec);
  check('other observations are not', codecSeen('mixed', { verdict: 'decoding' }) === undefined && codecSeen('teams-codec', { verdict: 'Ann' }) === undefined
    && codecSeen('teams-codec', null) === undefined);
  const base = { available: true, firstReadyAt: 1000 } as Parameters<typeof whyLeft>[1];
  check('why it left', whyLeft('left_alone', base) === 'alone, no stream'
    && whyLeft('left_alone', { ...base, firstTrackAt: 1200 }) === 'alone, stream silent'
    && whyLeft('left_alone', { ...base, firstTrackAt: 1200, firstRemoteAudioAt: 1300, rosterEmptySince: 5 }) === 'alone, people gone'
    && whyLeft('evicted', base) === 'evicted' && whyLeft(undefined, base) === 'unknown');
  const line = hearingLine({ snapshot: { ...base, firstTrackAt: 1900, mostOthers: 3 }, reason: 'stopped', image: '0.0.1', pages: [codec, undefined] });
  check('one line, of counts and fixed words', !line.includes('\n') && line === 'teams-hearing {"first_stream_ms":900,"first_sound_ms":"never",'
    + '"pages":[{"codec":"decoding","configs_seen":2,"configs_rewritten":1},{"codec":"unknown"}],"most_others":3,"second_entry":null,"left":"stopped","image":"0.0.1"}', line);
  const noStream = { snapshot: { ...base, mostOthers: 2, speakingReadable: true }, image: 'x', pages: [] };
  check('the line says why it did not enter again, where it may', hearingLine({ ...noStream, mayEnterAgain: true }).includes('"second_entry":"not triggered: nobody shown speaking"')
    && hearingLine(noStream).includes('"second_entry":null'));
  process.exit(failed ? 1 : 0);
};
void main();
