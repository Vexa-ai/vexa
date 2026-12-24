/**
 * When a bot that hears no sound stream in a Teams call enters a second time, and what comes of it: the real activity
 * record, a mocked clock, and a stand-in for the second page.
 * Run: tsx src/join/tests/second-entry.test.ts
 */
import { mock } from 'node:test';
import { createRemoteAudioActivityTap, type RemoteAudioActivityTap } from '../../orchestrator/aloneness/activity-tap.js';
import type { JoinOutcome } from '../../orchestrator/ports.js';
import { freeMemory } from '../free-memory.js';
import { createSecondEntry, SECOND_ENTRY_LIMIT_MS, secondEntryWaitMs, whyNotTriggered, type SecondEntryReport } from '../second-entry.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};

const people = (n: number) => ({ participants: n, named: n, selfSeen: true });
type Room = (second: number, activity: RemoteAudioActivityTap) => void;
const room = (named: number, held = 0, live = 0): Room => (_s, a) => {
  a.observeStreamPresence?.(live, false, held); a.observeRosterScan?.(people(named));
  if (named) a.observeOtherSpeaking?.();
};
const noStream = room(2);
/** Two people and no stream; the page marks speech in the seconds `spoken` says, and can show it if `observable`. */
const talk = (spoken: (s: number) => boolean, observable = 2): Room => (s, a) => {
  a.observeStreamPresence?.(0, false, 0); a.observeRosterScan?.({ ...people(2), observable });
  if (spoken(s)) a.observeOtherSpeaking?.();
};

interface Run { asks: number[]; withdrawn: number; tookOver: number; report?: SecondEntryReport; not?: string }
interface Plan { answer?: JoinOutcome | 'throws' | 'never'; answerAfter?: number; untilSec?: number; stopAt?: number; openFails?: boolean; recorded?: (s: number) => boolean; freeMb?: (s: number) => number | undefined }

/** Plays a call second by second. The page reports every 2 s, as the real one does. */
async function call(play: Room, plan: Plan = {}): Promise<Run> {
  mock.timers.enable({ apis: ['Date', 'setInterval', 'setTimeout'], now: 1_000_000 });
  const settle = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
  try {
    const activity = createRemoteAudioActivityTap();
    const run: Run = { asks: [], withdrawn: 0, tookOver: 0 };
    let second = 0;
    const entry = createSecondEntry({
      waitMs: 45_000, snapshot: () => activity.snapshot(), recorded: () => plan.recorded?.(second) ?? false,
      freeMemory: () => { const mb = plan.freeMb?.(second); return mb === undefined ? undefined : mb * 1024 ** 2; }, log: () => {},
      async ask() {
        run.asks.push(second);
        if (plan.openFails) throw new Error('no page');
        return {
          answer: new Promise<JoinOutcome>((resolve, reject) => {
            if (plan.answer === 'never') return;
            setTimeout(() => (plan.answer === 'throws' ? reject(new Error('x')) : resolve((plan.answer ?? 'admitted') as JoinOutcome)),
              (plan.answerAfter ?? 10) * 1000);
          }),
          async withdraw() { run.withdrawn++; },
          async takeOver() { run.tookOver++; },
        };
      },
    });
    activity.ready();
    entry.start();
    for (; second < (plan.untilSec ?? 600); second++) {
      if (second === plan.stopAt) void entry.stop();
      if (second % 2 === 0) play(second, activity);
      mock.timers.tick(1000);
      await settle();
    }
    run.report = entry.report(); run.not = whyNotTriggered(activity.snapshot());
    return run;
  } finally { mock.timers.reset(); }
}

const main = async () => {
  let r = await call(noStream);
  check('no stream and two people shown: asks once, at 45 s', r.asks.length === 1 && r.asks[0] >= 44 && r.asks[0] <= 48, r);
  check('… let in: moves, withdraws nothing', r.tookOver === 1 && r.withdrawn === 0, r);
  check('… the record says why, and that it was let in', r.report?.why === 'no_sound_stream' && r.report.outcome === 'let_in'
    && r.report.asked_after_ms >= 45_000 && r.report.took_ms >= 9_000, r.report);

  for (const [name, play] of Object.entries<Room>({
    'nobody else is shown': room(0),
    'the participant list was never read': (_s, a) => { a.observeStreamPresence?.(0, false, 0); a.observeOtherSpeaking?.(); },
    'the list is no longer read': (s, a) => { a.observeStreamPresence?.(0, false, 0); a.observeOtherSpeaking?.(); if (s < 10) a.observeRosterScan?.(people(2)); },
    'the page says nothing of its streams': (_s, a) => { a.observeRosterScan?.(people(2)); a.observeOtherSpeaking?.(); },
    'the page does not count its tracks': (_s, a) => { a.observeStreamPresence?.(0); a.observeRosterScan?.(people(2)); a.observeOtherSpeaking?.(); },
    'a track is there and nobody speaks (muted)': room(2, 1, 0),
    'a stream came and went before 45 s': (s, a) => (s < 20 ? room(2, 1, 1) : noStream)(s, a),
    'sound was heard': (_s, a) => { noStream(0, a); a.observeRemoteEnergy(0.02); },
  })) {
    r = await call(play);
    check(`never asks: ${name}`, r.asks.length === 0 && r.report === undefined, r);
  }
  for (const [name, play, not] of [
    ['nobody is shown speaking (all muted)', talk(() => false), 'not triggered: nobody shown speaking'],
    ['the page has no place to show speech', talk(() => false, 0), 'not triggered: speaking not readable'],
    ['somebody spoke for 30 s only', talk((s) => s < 30), 'not triggered: others spoke too briefly'],
    ['one short remark every 20 s', talk((s) => s % 20 === 0), 'not triggered: others spoke too briefly'],
  ] as const) {
    r = await call(play);
    check(`never asks: ${name}; the line says so`, r.asks.length === 0 && r.report === undefined && r.not === not, r);
  }
  r = await call(talk((s) => s >= 100));
  check('a silent start: the 45 s count from the first speech', r.asks.length === 1 && r.asks[0] >= 144 && r.asks[0] <= 149, r);
  r = await call(talk((s) => s % 12 === 0));
  check('pauses of 12 s do not break the 45 s', r.asks.length === 1 && r.asks[0] <= 60, r);
  r = await call(room(2, 1, 1));
  check('a stream came: nothing to explain', r.not === undefined, r);
  r = await call(noStream, { recorded: () => true });
  check('never asks: sound of the page is being recorded', r.asks.length === 0, r);
  r = await call((s, a) => (s < 100 ? room(0) : noStream)(s, a));
  check('the 45 s count from the first other person, not from the bot’s entry', r.asks.length === 1 && r.asks[0] >= 144 && r.asks[0] <= 149, r);
  r = await call((s, a) => (s < 30 || s >= 40 ? noStream : room(0))(s, a));
  check('… and start again when the room was empty in between', r.asks.length === 1 && r.asks[0] >= 84 && r.asks[0] <= 89, r);

  for (const [answer, outcome] of [['timeout', 'second_lobby_timeout'], ['rejected', 'second_lobby_rejected'],
    ['error', 'second_join_failed'], ['throws', 'second_join_failed']] as const) {
    r = await call(noStream, { answer });
    check(`${answer}: keeps the first seat, says ${outcome}, never asks again`,
      r.report?.outcome === outcome && r.withdrawn === 1 && r.tookOver === 0 && r.asks.length === 1, r);
  }
  r = await call(noStream, { openFails: true });
  check('a page that does not open: keeps the first seat', r.report?.outcome === 'second_join_failed' && r.tookOver === 0 && r.asks.length === 1, r);
  r = await call(noStream, { answer: 'never' });
  check('no answer at all: taken back at the limit', r.report?.outcome === 'second_lobby_timeout' && r.withdrawn === 1
    && r.report.took_ms >= SECOND_ENTRY_LIMIT_MS && r.report.took_ms < SECOND_ENTRY_LIMIT_MS + 3000, r);
  r = await call((s, a) => (s < 60 ? noStream : room(2, 1, 1))(s, a), { answer: 'never' });
  check('a stream comes to the first page meanwhile: taken back', r.report?.outcome === 'sound_arrived' && r.withdrawn === 1 && r.tookOver === 0, r);
  r = await call((s, a) => (s < 60 ? noStream : room(0))(s, a), { answer: 'never' });
  check('everybody left meanwhile: taken back', r.report?.outcome === 'people_left' && r.withdrawn === 1, r);
  r = await call((s, a) => (s < 60 ? noStream : (_n: number, t: RemoteAudioActivityTap) => t.observeStreamPresence?.(0, false, 0))(s, a), { answerAfter: 40 });
  check('a list that could not be read for a while does not take it back', r.report?.outcome === 'let_in', r);
  r = await call(noStream, { stopAt: 50, answer: 'never' });
  check('the meeting ended meanwhile: taken back', r.report?.outcome === 'meeting_ended' && r.withdrawn === 1 && r.tookOver === 0, r);
  r = await call(noStream, { stopAt: 30 });
  check('the meeting ended before 45 s: never asks', r.asks.length === 0, r);

  r = await call(noStream, { freeMb: () => 600 });
  check('too little memory for a second page: never asks, and says so', r.asks.length === 0 && r.report?.outcome === 'not_enough_memory', r);
  r = await call(noStream, { freeMb: (s) => (s < 100 ? 600 : 1200) });
  check('… asks when memory comes free', r.asks.length === 1 && r.asks[0] >= 99 && r.report?.outcome === 'let_in', r);
  r = await call(noStream, { answer: 'never', freeMb: (s) => (s < 60 ? 1200 : 150) });
  check('memory runs out while it waits: taken back, the first seat kept', r.report?.outcome === 'not_enough_memory' && r.withdrawn === 1 && r.asks.length === 1, r);
  const cgroup = (max: string) => (file: string) => ({ 'memory.max': max, 'memory.current': '700', 'memory.stat': 'anon 5\ninactive_file 100\nactive_file 9\n' }[file]!);
  check('free memory: the limit less what is used, droppable cache given back', freeMemory(cgroup('1000\n')) === 400);
  check('… unknown without a limit or a cgroup', freeMemory(cgroup('max\n')) === undefined && freeMemory(() => { throw new Error('none'); }) === undefined);

  const warned: string[] = [];
  const wait = (env: NodeJS.ProcessEnv, inv = { platform: 'teams' } as { platform: string; authenticated?: boolean }) =>
    secondEntryWaitMs(inv, env, (m) => warned.push(m));
  check('settings: 45 s unless told otherwise', wait({}) === 45_000 && wait({ VEXA_TEAMS_SECOND_ENTRY_SEC: '90' }) === 90_000);
  check('settings: off is off', wait({ VEXA_TEAMS_SECOND_ENTRY: 'off' }) === undefined && wait({ VEXA_TEAMS_SECOND_ENTRY: 'OFF' }) === undefined
    && wait({ VEXA_TEAMS_SECOND_ENTRY: 'false' }) === undefined && wait({ VEXA_TEAMS_SECOND_ENTRY: 'on' }) === 45_000);
  check('settings: a value out of bounds is said and ignored', wait({ VEXA_TEAMS_SECOND_ENTRY_SEC: '5' }) === 45_000 && warned.length === 1, warned);
  check('only a guest bot in Teams', wait({}, { platform: 'zoom' }) === undefined && wait({}, { platform: 'teams', authenticated: true }) === undefined);
  process.exit(failed ? 1 : 0);
};
void main();
