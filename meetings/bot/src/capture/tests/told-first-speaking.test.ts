/**
 * A meeting that has to be told first: before the notice is in its chat, who spoke and when reaches neither the
 * captured-signal tape nor the lane nor the meeting record, whether the page says it by name (a speaker hint) or by
 * transport (a source that starts or stops sounding). That somebody is there is still noticed, before and after. Once
 * the meeting was told, all of it passes as before, and a bot that never had to wait passes it from the start.
 *
 * Jitsi is the platform a told-first meeting has these signals on; Zoom shows that the bridge treats every mixed-lane
 * page alike. The page is a stand-in: it answers no frame question, so the Jitsi capture runs on the page itself.
 * Run: tsx src/capture/tests/told-first-speaking.test.ts
 */
import { startCaptureBridge } from '../bridge.js';
import type { Invocation } from '../../config/index.js';
import { createRefusalGate, type RefusalGate } from '../../refusal/gate.js';
import type { BotPipeline } from '../../transcription/index.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
type Call = (...args: unknown[]) => void;

async function meeting(platform: string, gate: RefusalGate) {
  const calls = new Map<string, Call>();
  const page = { exposeFunction: async (name: string, fn: Call) => { calls.set(name, fn); }, evaluate: async () => {} };
  const taped: string[] = [], lane: string[] = [], present: string[] = [], speaking: string[] = [];
  const telemetry = {
    captureFrame() {},
    captureHint: (h: { name: string }) => { taped.push(`hint:${h.name}`); },
    captureCsrc: (r: { csrc: number }) => { taped.push(`csrc:${r.csrc}`); },
  };
  const pipeline = new Proxy({}, {
    get: (_t, name) => (name === 'recordHint' ? (who: string) => { lane.push(`hint:${who}`); }
      : name === 'recordTransportEvent' ? (ev: { csrc: number }) => { lane.push(`csrc:${ev.csrc}`); }
      : name === 'hintCounters' ? undefined : () => {}),
  }) as BotPipeline;
  const activity = new Proxy({}, {
    get: (_t, name) => (name === 'observeRemoteSource' ? () => { present.push('source'); } : () => {}),
  });
  const who = { seen() {}, speaking: (name: string) => { speaking.push(name); } };
  const inv = { platform, botName: 'Bot', nativeMeetingId: 'x', meetingUrl: 'https://fixture.test/x' } as unknown as Invocation;
  const stop = await startCaptureBridge(page as never, inv, pipeline, gate, telemetry as never, undefined, activity as never,
    who as never);
  const speak = (): void => {
    calls.get('__vexaSpeakerHint')!('Anna', Date.now(), false);
    calls.get('__vexaCsrc')!(7, true, Date.now(), 0.5);
  };
  return { speak, taped, lane, present, speaking, stop };
}

for (const platform of ['jitsi', 'zoom']) {
  {
    const gate = createRefusalGate({ waiting: true });
    const m = await meeting(platform, gate);
    m.speak();
    check(`${platform}, before the notice: nothing of who spoke is taped`, m.taped.length === 0, m.taped);
    check(`${platform}, before the notice: nothing of who spoke reaches the lane`, m.lane.length === 0, m.lane);
    check(`${platform}, before the notice: nobody is noted as speaking`, m.speaking.length === 0, m.speaking);
    check(`${platform}, before the notice: a source that sounds still says somebody is there`, m.present.length === 1, m.present);
    gate.open();
    m.speak();
    check(`${platform}, once told: the hint and the edge are taped`, m.taped.join() === 'hint:Anna,csrc:7', m.taped);
    check(`${platform}, once told: the hint and the edge reach the lane`, m.lane.join() === 'hint:Anna,csrc:7', m.lane);
    check(`${platform}, once told: the speaker is noted`, m.speaking.join() === 'Anna', m.speaking);
    check(`${platform}, once told: a source that sounds still says somebody is there`, m.present.length === 2, m.present);
    gate.closeAll('participant_refused');
    m.speak();
    check(`${platform}, after a refusal: nothing more is taped`, m.taped.length === 2, m.taped);
    await m.stop();
  }
  {
    const m = await meeting(platform, createRefusalGate());
    m.speak();
    check(`${platform}, a bot that did not have to wait tapes both from the start`, m.taped.join() === 'hint:Anna,csrc:7', m.taped);
    check(`${platform}, a bot that did not have to wait hands both to the lane from the start`,
      m.lane.join() === 'hint:Anna,csrc:7', m.lane);
    check(`${platform}, a bot that did not have to wait notes the speaker from the start`, m.speaking.join() === 'Anna', m.speaking);
    await m.stop();
  }
}

console.log(failed === 0 ? '\n✅ told first, speaking: all green' : `\n❌ told first, speaking: ${failed} failure(s)`);
process.exit(failed === 0 ? 0 : 1);
