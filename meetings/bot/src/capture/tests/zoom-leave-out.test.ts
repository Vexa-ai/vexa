/**
 * Zoom with leave-out words, from the page to the gate: the scans arrive, and nothing beside the sound names whoever
 * refused. The page's capture script is a stand-in, so no bundle is needed. Run: npx tsx src/capture/tests/zoom-leave-out.test.ts
 */
import type { Invocation } from '../../config/index.js';
import type { ParticipantObserver } from '../../orchestrator/retained-context.js';
import { createRefusalGate } from '../../refusal/gate.js';
import { createTrackPersonFilter } from '../../refusal/leave-one-out-tracks.js';
import type { Scan } from '../../refusal/person-filter.js';
import type { BotPipeline } from '../../transcription/lane.js';
import { startCaptureBridge } from '../bridge.js';
import { createChatSender } from '../chat-send.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};
const g = globalThis as any;
interface Watcher {
  log?: (m: string) => void;
  onScan?: (lit: string[], unnamed: number, tiles: string[]) => void;
  onSpeakerChange: (name: string | null) => void;
}

type Bind = (ch: number, name: string, votes: number) => void;

/** One launch over a stand-in page. The gate is real; what it is told is written down. */
async function launch(fields: object) {
  for (const k of Object.keys(g)) if (k.startsWith('__vexa')) delete g[k];
  const logs: string[] = [], scans: Scan[] = [], order: string[] = [], spoke: string[] = [];
  const made = {} as { watcher: Watcher; bind: Bind };
  g.AudioContext = class { destination = {}; resume() {} close() {} };
  g.VexaBrowserUtils = {
    createZoomChat: (o: { onReadable: (yes: boolean) => void }) => { o.onReadable(true); return { destroy() {} }; },
    createTrackNameResolver: (o: { onBind: Bind }) => { made.bind = o.onBind; return { onSpeak() {}, markHot() {}, resolve() {} }; },
    createZoomSpeakers: (o: Watcher) => { made.watcher = o; return { destroy() {}, getRoster: () => ['Ada', 'Bo'] }; },
  };
  g.logBot = (m: string) => logs.push(m);
  const page = {
    async exposeFunction(name: string, fn: unknown): Promise<void> { g[name] = fn; },
    async evaluate(fn: (arg: never) => unknown, arg?: unknown): Promise<unknown> { return fn(arg as never); },
  } as never;
  const inv = { platform: 'zoom', botName: 'Notes', ...fields } as Invocation;
  const real = createRefusalGate({ onePersonAtATime: { filter: createTrackPersonFilter } });
  const gate = Object.create(real, {
    shown: { value: (s: Scan) => { scans.push(s); order.push('scan'); real.shown(s); } },
    captureRestarted: { value: () => { order.push('restarted'); real.captureRestarted(); } },
  }) as typeof real;
  const participants: ParticipantObserver = {
    seen: (name) => { spoke.push(`seen ${name}`); },
    speaking: (name, _t, isEnd) => { spoke.push(`${name} ${isEnd ? 'ends' : 'begins'}`); },
  };
  const pipeline = { feedAudio() {}, feedMixedAudio() {}, recordHint() {} } as unknown as BotPipeline;
  const stop = await startCaptureBridge(page, inv, pipeline, gate, undefined, {}, undefined, participants);
  return { page, inv, gate: real, ...made, logs, scans, order, spoke, stop };
}

const LEAVE_OUT = { chatNotice: 'n', chatNoticeFirst: true, chatLeaveOutWords: ['not me'], captureSignalEnabled: false };
{
  const m = await launch(LEAVE_OUT);
  m.watcher.onScan?.(['Bo'], 0, ['Ada', 'Bo']);
  check('each scan reaches the gate, on the page\'s clock', m.scans.length === 1 && m.scans[0].lit.join() === 'Bo' && m.scans[0].unnamed === 0
    && m.scans[0].tiles.join() === 'Ada,Bo' && Math.abs(m.scans[0].tMs - Date.now()) < 1000, JSON.stringify(m.scans));
  check('the gate is told that channel numbers begin anew, before the first scan', m.order.join() === 'restarted,scan', m.order.join());
  m.watcher.onSpeakerChange('Ada');
  check('they can be left out by it', m.gate.refuse('Bo'));
  m.spoke.length = 0;
  m.watcher.onSpeakerChange('Bo');
  m.watcher.onSpeakerChange('Ada');
  g.__vexaParticipantSeen('Bo');
  check('no name or speaking time of theirs is noted any more, and the turn before theirs has its end',
    m.spoke.join() === 'Ada ends,Ada begins', m.spoke.join());
  m.bind(0, 'Bo', 3);
  m.watcher.log?.('SPEAKER_START: Bo');
  check('the page\'s log names nobody', m.logs.length > 0 && !m.logs.some((l) => /\b(Ada|Bo)\b/.test(l)), m.logs.join(' | '));
  const said = await createChatSender(m.page, m.inv).send('Not me!');
  check('the bot does not write a leave-out word, which would count as somebody\'s', !said.sent && said.reason === 'stop_word', JSON.stringify(said));
  await m.stop();
}
{
  const m = await launch({});
  check('without the option the page is not asked for scans', m.watcher.onScan === undefined && m.watcher.log !== undefined);
  await m.stop();
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nzoom, one person left out: all passed');
process.exit(0);
