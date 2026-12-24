/**
 * A bot that moved to a second page keeps the answer it got on the first: one gate stands before the capture and the
 * recording of both pages, and the chat of the page in use is the one that is read. A first page that no longer answers
 * does not make the second be heard twice.
 * Run: tsx src/wiring/tests/second-page-refusal.test.ts
 */
import { mock } from 'node:test';
import type { Page } from '@vexa/remote-browser';
import { startCaptureBridge } from '../../capture/index.js';
import type { Invocation } from '../../config/index.js';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/activity-tap.js';
import type { JoinDriver } from '../../orchestrator/ports.js';
import type { BotRecordingSink } from '../../recording/chunk-sink.js';
import { recordingUntilRefused } from '../../refusal/after-refusal.js';
import { createRefusalGate } from '../../refusal/gate.js';
import type { BotPipeline } from '../../transcription/index.js';
import { chatPerPage, wireMeetingChat } from '../meeting-chat.js';
import { createTeamsSeat } from '../teams-seat.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
const settle = async () => { for (let i = 0; i < 100; i++) await Promise.resolve(); };
type Call = (...args: unknown[]) => void;

async function meeting(refuseOn: 'nowhere' | 'first' | 'second', firstPageAnswers = true, secondReadsChat = true) {
  mock.timers.enable({ apis: ['Date', 'setInterval', 'setTimeout'], now: 1_000_000 });
  const inv = { platform: 'teams', botName: 'Bot', nativeMeetingId: 'x', chatStopWords: ['stop'] } as unknown as Invocation;
  const heard: string[] = [], kept: string[] = [], left: string[] = [], speaking: string[] = [], lines: string[] = [];
  let frozen = false;
  const page = (id: string) => {
    const calls = new Map<string, Call>();
    return { id, calls, exposeFunction: async (name: string, fn: Call) => { calls.set(name, fn); }, evaluate: async () => {
      if (frozen && id === 'one') await new Promise(() => {});
      return id === 'one' || secondReadsChat;      // what the chat reader answers
    }, on() {}, async close() {}, async bringToFront() {} };
  };
  const one = page('one'), two = page('two');
  const driver = { join: async () => 'admitted', onRemoval: () => () => {}, async leave() {}, async withdraw() {} } as unknown as JoinDriver;
  const activity = createRemoteAudioActivityTap();
  const gate = createRefusalGate();
  const seat = createTeamsSeat({
    waitMs: 45_000, first: one as unknown as Page, driver, openPage: async () => two as unknown as Page, driverFor: () => driver,
    snapshot: () => activity.snapshot(), recorded: () => false, log: () => {} });
  const recording = recordingUntilRefused({
    chunk: (key: string) => { if (!seat.moving()) kept.push(key); }, startFailed() {}, async close() {}, report: () => undefined,
  } as unknown as BotRecordingSink, gate);
  const chat = wireMeetingChat(inv, { async publish(line: { text: string }) { lines.push(line.text); } } as never, { async send() { return { sent: false }; } } as never, gate);
  chat.onReady({ stop: (_how: string, why?: string) => { left.push(why ?? ''); } } as never);
  const lane = new Proxy({}, { get: (_t, name) => (name === 'feedMixedAudio' ? (pcm: Float32Array) => { heard.push(pcm.length ? 'frame' : ''); }
    : name === 'hintCounters' ? undefined : () => {}) }) as BotPipeline;
  const who = { seen() {}, speaking: (name: string) => { speaking.push(name); } };
  const withChat = chatPerPage(chat, inv);
  await seat.startCapture((on) => withChat((sink) => startCaptureBridge(on, inv, lane, gate, undefined, sink, activity, who as never)));

  /** What one page sends in a moment of the meeting. */
  const moment = (on: typeof one): { heard: number; kept: number; speaking: number } => {
    const before = [heard.length, kept.length, speaking.length];
    on.calls.get('__vexaPerSpeakerAudioData')!(0, [0.1, 0.2], Date.now());
    on.calls.get('__vexaSpeakerHint')!('Anna', Date.now(), false);
    recording.chunk(on.id, 0, false, 'webm', new Uint8Array([1]));
    return { heard: heard.length - before[0], kept: kept.length - before[1], speaking: speaking.length - before[2] };
  };
  const say = (on: typeof one, text = 'stop') => on.calls.get('__vexaChatMessage')!('Anna', text);

  say(one, 'hello');

  if (refuseOn === 'first') say(one);
  const closedAt = gate.state;
  frozen = !firstPageAnswers;
  let during: ReturnType<typeof moment> | undefined;
  // The second entry needs a call in which no sound came: the marks of the page are given here.
  activity.ready();
  for (let i = 0; i < 60; i++) {
    activity.observeStreamPresence?.(0, false, 0); activity.observeRosterScan?.({ participants: 2, named: 2, selfSeen: true }); activity.observeOtherSpeaking?.();
    mock.timers.tick(1000); await settle();
    if (!during && two.calls.size > 0) { await settle(); during = moment(two); }
  }
  const moved = seat.secondEntry()?.outcome === 'let_in' && two.calls.size > 0;
  if (moved) {
    // The second reader reads from when the bot was let in, so it meets the first one's line again.
    say(two, 'hello'); say(two, 'hello'); say(two, 'and more');
    one.calls.get('__vexaChatLost')!();      // the page that was left
  }
  const readable = gate.state;
  if (refuseOn === 'second') { moment(two); say(two); }
  const after = moved ? moment(two) : undefined;
  const fromFirst = moment(one).heard;
  mock.timers.reset();
  return { moved, closedAt, state: gate.state, during, after, fromFirst, left, lines, readable };
}

const nobody = await meeting('nowhere');
check('nobody refused: the second page is heard, recorded, and its speakers noted', nobody.moved && nobody.state === 'open'
  && JSON.stringify(nobody.after) === '{"heard":1,"kept":1,"speaking":1}', nobody);
check('a line that both pages read is kept once, and a second one like it too', nobody.lines.join() === 'hello,hello,and more', nobody.lines);
check('the page that was left does not say that the chat is lost', nobody.readable === 'open' && nobody.left.length === 0, nobody);
const unread = await meeting('nowhere', true, false);
check('the chat cannot be read on the second page: nothing is kept, and the bot leaves', unread.moved && unread.state === 'closed'
  && unread.left.join() === 'chat_not_readable' && JSON.stringify(unread.after) === '{"heard":0,"kept":0,"speaking":0}', unread);
const stuck = await meeting('nowhere', false);
check('the first page no longer answers: the second is still heard once', stuck.moved
  && stuck.during?.heard === 1 && stuck.after?.heard === 1, stuck);
check('… and the first is not read for good', stuck.fromFirst === 0, stuck);
const first = await meeting('first');
check('refused on the first page: still refused on the second', first.moved && first.closedAt === 'closed' && first.state === 'closed'
  && JSON.stringify(first.after) === '{"heard":0,"kept":0,"speaking":0}', first);
check('… and the bot was told to leave once', first.left.length === 1, first.left);
const second = await meeting('second');
check('a line on the second page is read as on the first', second.moved && second.state === 'closed'
  && JSON.stringify(second.after) === '{"heard":0,"kept":0,"speaking":0}' && second.left.length === 1, second);
process.exit(failed ? 1 : 0);
