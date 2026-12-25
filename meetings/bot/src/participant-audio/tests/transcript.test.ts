/** The transcript beside the feed: it gets the same frames without the feed and with one whose receiver is never there. */
import type { Page } from '@vexa/remote-browser';
import { startCaptureBridge } from '../../capture/bridge.js';
import { startTeamsChat } from '../../capture/page/teams-chat.js';
import { startZoomChat } from '../../capture/page/zoom-chat.js';
import { createRefusalGate } from '../../refusal/gate.js';
import type { BotPipeline } from '../../transcription/index.js';
import { createParticipantAudio } from '../index.js';
import type { Invocation } from '../../config/index.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
type Call = (...args: any[]) => void;

/** The transcript's frames for the same sound on one platform. */
async function run(platform: string, feed: 'off' | 'on'): Promise<string[]> {
  const transcript: string[] = [];
  const exposed = new Map<string, Call>();
  const page: any = {
    exposeFunction: async (name: string, fn: Call) => { exposed.set(name, fn); },
    // The chat is there to be read: without it the bot does not start where somebody may refuse.
    evaluate: async (fn: unknown) => (fn === startZoomChat || fn === startTeamsChat ? true : undefined), frames: () => [page], mainFrame: () => page, url: () => 'https://meeting.example/',
  };
  const show = (kind: string, channel: unknown, name: unknown, pcm: Float32Array, ts?: number) =>
    `${kind} ${channel} ${name} ${ts} ${Array.from(pcm).join(',')}`;
  const pipeline = {
    async start() { /* stub */ }, async stop() { /* stub */ }, recordHint() { /* stub */ },
    feedAudio: (ch: number, name: string | undefined, pcm: Float32Array, ts: number) => { transcript.push(show('one', ch, name, pcm, ts)); },
    feedMixedAudio: (pcm: Float32Array, ts: number) => { transcript.push(show('mix', '-', '-', pcm, ts)); },
  } as unknown as BotPipeline;
  const inv = { platform, meetingUrl: 'https://meeting.example/', botName: 'Vexa', redisUrl: 'redis://x', transcribeEnabled: true,
    chatNotice: 'Write stop to end it.', chatStopWords: ['stop'],
    ...(feed === 'on' && { participantAudio: { url: 'wss://sound.example.com/', secret: 'x'.repeat(32) } }) } as Invocation;
  const gate = createRefusalGate();
  const sound = createParticipantAudio(inv, gate, { isRead: async () => true, postNotice: async () => true }, { dial: async () => { throw new Error('nobody there'); }, off: new Set(), log: () => { /* quiet */ } });
  if (feed === 'on') check(`${platform}: the feed ${platform === 'teams' ? 'does not run' : 'runs'}`, !!sound === (platform !== 'teams'));
  sound?.people({ arrivals: 1, readable: true });
  await sound?.beforeNotice();
  sound?.notice(true);
  const stop = await startCaptureBridge(page as Page, inv, pipeline, gate);
  exposed.get('__vexaPerSpeakerAudioData')!(0, [0.1, 0.2], 1000);
  exposed.get('__vexaNamedAudioData')!(1, 'Anna', [0.3, 0.4], 1256);
  await stop();
  await sound?.close();
  return transcript;
}

for (const platform of ['google_meet', 'zoom', 'teams']) {
  const off = await run(platform, 'off'), on = await run(platform, 'on');
  check(`${platform}: the transcript gets the same frames`, off.length === 2 && JSON.stringify(off) === JSON.stringify(on), on);
}
process.exit(failed ? 1 : 0);
