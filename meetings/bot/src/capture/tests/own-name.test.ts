/**
 * Who is the bot itself among Teams' speakers: its own name, or its name as Teams decorates it ("Vexa Bot
 * (Unverified)", "Vexa Bot 2" for a repeated name), and nobody else. Somebody else who speaks is what wakes a Teams bot that cannot hear.
 *
 * The page is a stand-in that only takes the functions the bridge exposes; the test calls the speaker hint as the
 * page's script would. Run: npx tsx src/capture/tests/own-name.test.ts
 */
import { startCaptureBridge } from '../bridge.js';
import { createRefusalGate } from '../../refusal/gate.js';
import type { BotPipeline } from '../../transcription/lane.js';
import type { Invocation } from '../../config/index.js';
import type { RemoteAudioActivityTap } from '../../orchestrator/aloneness/index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

/** The speakers, among `names`, that the bot takes as somebody else speaking. */
async function othersHeard(botName: string, names: string[]): Promise<string[]> {
  const exposed: Record<string, (...args: unknown[]) => unknown> = {};
  const page = {
    async exposeFunction(name: string, fn: (...args: unknown[]) => unknown): Promise<void> { exposed[name] = fn; },
    async evaluate(): Promise<unknown> { return undefined; },
  } as never;
  const heard: string[] = [];
  let speaking = '';
  // Every other reading of the activity tap does nothing here.
  const activity = new Proxy({}, {
    get: (_t, key) => (key === 'observeOtherSpeaking' ? () => { heard.push(speaking); } : () => { /* not read */ }),
  }) as RemoteAudioActivityTap;
  const pipeline = {
    async start() { /* */ }, async stop() { /* */ }, feedAudio() { /* */ }, feedMixedAudio() { /* */ }, recordHint() { /* */ },
  } as unknown as BotPipeline;
  const inv = { platform: 'teams', meetingUrl: 'https://fixture.test/m', botName, redisUrl: 'redis://test', transcribeEnabled: false } as Invocation;
  const stop = await startCaptureBridge(page, inv, pipeline, createRefusalGate(), undefined, undefined, activity);
  for (const name of names) {
    speaking = name;
    exposed.__vexaSpeakerHint(name, Date.now(), false);
  }
  await stop();
  return heard;
}

{
  const own = ['Vexa Bot', 'Vexa Bot (Unverified)', '  vexa bot  ', 'Vexa Bot 2', 'Vexa Bot (2)', 'Vexa Bot (Guest) 2'];
  const heard = await othersHeard('Vexa Bot', [...own, 'Vexa Botanist', 'Vexa Bot Two', 'Vexa Bot (Sales)', 'Ada']);
  check('the bot itself, bare or as Teams decorates it (a qualifier, a number for a repeated name), is not somebody else',
    own.every((n) => !heard.includes(n)), JSON.stringify(heard));
  check('a person whose name begins with the bot\'s name, or adds a word of their own, is somebody else',
    heard.includes('Vexa Botanist') && heard.includes('Vexa Bot Two') && heard.includes('Vexa Bot (Sales)'), JSON.stringify(heard));
  check('anybody else is somebody else', heard.includes('Ada'), JSON.stringify(heard));
}
{
  const heard = await othersHeard('', ['Ada', 'Grace']);
  check('a bot with no name takes nobody as itself', heard.join() === 'Ada,Grace', JSON.stringify(heard));
}

console.log(failed === 0 ? '\n✅ own name: all green' : `\n❌ own name: ${failed} failure(s)`);
process.exit(failed === 0 ? 0 : 1);
