/**
 * A waiting room that appears late is still reported. OFFLINE: the shipped Google Meet admission wait,
 * join driver and orchestrator, on a fake page and a fake clock.
 *
 * Meet's pre-join page can show neither the lobby nor the call for longer than the 10 s after which the
 * wait asks for help (`needs_help`). When the lobby then shows, the meeting must move to
 * `awaiting_admission`: the bot is simply waiting for the host.
 * Run: npx tsx src/orchestrator/tests/late-lobby.test.ts
 */
import '../../../scripts/test-clock.mjs';
import * as bakedJoin from '@vexa/join';
import { createBrowserJoinDriver } from '../../join/driver.js';
import { createOrchestrator } from '../index.js';
import { buildJoinEvidence } from '../../join/evidence.js';
import type { JoinModule } from '../../join/loader.js';
import { type Invocation, canTransition, type Act, type LifecycleEvent } from '../../config/index.js';
import { noopAloneness, noopPipeline } from './test-doubles.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

delete process.env.DISPLAY;   // asking for help starts a live view where there is a display
const LOBBY = 'text=Asking to be let in';
const START = Date.parse('2026-01-01T00:00:00Z');
let clock = START;
Date.now = () => clock;

/** A Meet page: nothing readable, then the lobby from `lobbyAt`, then the call from `admitAt` (ms). */
function meetPage(lobbyAt: number, admitAt = Infinity) {
  const at = () => clock - START;
  const visible = (sel: string) => sel === LOBBY && at() >= lobbyAt && at() < admitAt;
  const element = (sel: string) => ({
    isVisible: async () => visible(sel), getAttribute: async () => null, boundingBox: async () => null, click: async () => {},
  });
  return {
    locator: (sel: string) => ({
      first: () => element(sel), nth: () => element(sel), count: async () => 0,
      evaluateAll: async () => (at() >= admitAt ? ['Jane Doe'] : []),
    }),
    mouse: { move: async () => {} },
    url: () => 'https://meet.google.com/abc-defg-hij',
    screenshot: async () => undefined,
    waitForTimeout: async (ms: number) => { clock += ms; },
    frames: () => [],
    on: () => {}, off: () => {}, removeListener: () => {}, evaluate: async () => undefined,
    isClosed: () => false, close: async () => {},
  };
}

/** The shipped join module, entered at its admission wait: the clicks before it need a real page. */
const fromAdmission: JoinModule = {
  ...bakedJoin,
  joinMeeting: (async (page: any, opts: any) => {
    bakedJoin.setHooks(opts.hooks);
    const admitted = await bakedJoin.waitForGoogleMeetingAdmission(page, opts.waitingRoomTimeoutMs, { platform: 'google_meet' });
    return { admitted, state: admitted ? 'admitted' : 'awaiting_admission' };
  }) as JoinModule['joinMeeting'],
};

async function drive(page: ReturnType<typeof meetPage>) {
  clock = START;
  const events: LifecycleEvent[] = [];
  const inv = {
    platform: 'google_meet', meetingUrl: 'https://meet.google.com/abc-defg-hij', botName: 'B', redisUrl: 'redis://r:6379',
    connectionId: 'c', automaticLeave: { waitingRoomTimeout: 120_000 },
  } as Invocation;
  let act: (a: Act) => unknown = () => {};
  const orchestrator = createOrchestrator(inv, {
    evidence: buildJoinEvidence,
    lifecycle: { async emit(e) { events.push(e); if (e.status === 'active') setTimeout(() => act({ action: 'leave' }), 5); } },
    join: { ...createBrowserJoinDriver(page as any, inv, () => clock, fromAdmission), onRemoval: () => () => {}, async leave() {} },
    pipeline: noopPipeline(), acts: { subscribe(h) { act = h; return () => {}; } }, aloneness: noopAloneness(),
  });
  const result = await orchestrator.run();
  return { events, result, walk: events.map((e) => (e.status === 'needs_help' ? `needs_help(${e.reason})` : e.status)) };
}

async function main(): Promise<void> {
  {
    const { walk } = await drive(meetPage(14_000, 40_000));
    check('lobby at 14 s, admitted at 40 s: the lobby is reported after the request for help',
      JSON.stringify(walk) === JSON.stringify(['joining', 'needs_help(unknown_blocking_state)', 'awaiting_admission', 'active', 'completed']),
      JSON.stringify(walk));
  }
  {
    const { events, walk } = await drive(meetPage(14_000));
    check('lobby at 14 s, nobody admits: the lobby is reported, and help is asked again as its wait runs out',
      JSON.stringify(walk) === JSON.stringify(['joining', 'needs_help(unknown_blocking_state)', 'awaiting_admission',
        'needs_help(waiting_room_timeout_approaching)', 'failed']), JSON.stringify(walk));
    const terminal = events[events.length - 1];
    check('it ends at the waiting room, as a host who did not answer',
      terminal.failure_stage === 'awaiting_admission' && terminal.completion_reason === 'awaiting_admission_timeout'
      && terminal.join_evidence?.attribution === 'host_action', JSON.stringify(terminal));
    check('every step is legal', events.every((e, i) => i === 0 || canTransition(events[i - 1].status, e.status)));
  }
  if (failed > 0) { console.log(`\n❌ late-lobby: ${failed} check(s) failed`); process.exit(1); }
  console.log('\n✅ late-lobby: a waiting room that shows after the bot asked for help is reported and recorded.');
}

void main();
