/** A line that says no: the gate closes first, the bot stops, and the line is not kept. Run: npx tsx src/wiring/tests/meeting-chat.test.ts */
import type { ChatSender } from '../../capture/index.js';
import type { Invocation } from '../../config/index.js';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import { createRefusalGate } from '../../refusal/gate.js';
import { wireMeetingChat } from '../meeting-chat.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};
const inv = { platform: 'google_meet', chatStopWords: ['stop'] } as Invocation;
const toldFirst = { ...inv, chatNotice: 'Taking notes.', chatNoticeFirst: true } as Invocation;

function harness(launch = inv, sent: () => Promise<unknown> = async () => ({ sent: true })) {
  const published: string[] = [], stops: string[] = [], gate = createRefusalGate({ waiting: launch.chatNoticeFirst === true });
  const transcript = { publish: async (s: { speaker: string; text: string }) => { published.push(`${s.speaker}: ${s.text}`); } } as unknown as TranscriptSink;
  const chat = wireMeetingChat(launch, transcript, { send: sent } as unknown as ChatSender, gate);
  return { chat, gate, published, stops, run: { stop: (_r?: string, why?: string) => { stops.push(`${why} ${gate.state}`); } } };
}
{
  const h = harness();
  h.chat.onReady(h.run);
  h.chat.onLine('Ada', "don't stop now");
  check('an ordinary line is published and changes nothing', h.published.join() === "Ada: don't stop now" && h.gate.state === 'open');
  h.chat.onLine('Bo', 'Stop!');
  check('a stop line closes the gate before the bot is told to leave', h.stops.join() === 'chat_stop:stop closed', h.stops.join());
  h.chat.onLine('Ada', 'why did it leave?');
  check('neither the stop line, its writer nor a later line is published', h.published.length === 1, h.published.join());
}
{
  const h = harness();
  h.chat.onLine('Bo', 'stop');
  check('a stop line read before the session is ready closes the gate at once', h.gate.state === 'closed');
  h.chat.onReady(h.run);
  check('and stops the bot when it is ready', h.stops.length === 1);
}
{
  const h = harness();
  h.gate.onRefusal(() => { throw new Error('listener'); });
  h.chat.onReady(h.run);
  h.chat.onLine('Bo', 'stop');
  check('a listener that fails does not keep the bot in the meeting', h.stops.length === 1);
}
{
  const h = harness(toldFirst);
  h.chat.onReady(h.run);
  h.chat.onLine('Ada', 'hello');
  check('told first: nothing passes and no line is kept before the notice', h.gate.state === 'waiting' && h.published.length === 0);
  await h.chat.announce();
  h.chat.onLine('Ada', 'hello again');
  check('told first: the posted notice opens the gate', h.gate.state === 'open' && h.published.length === 1 && h.stops.length === 0);
}
{
  const h = harness(toldFirst, async () => ({ sent: false, reason: 'unsupported_platform' }));
  await h.chat.announce();
  check('told first: a notice that cannot be posted closes the gate', h.gate.closedFor === 'notice_not_posted');
  h.chat.onReady(h.run);
  check('told first: and the bot leaves, saying why', h.stops.join() === 'chat_notice_not_posted closed', h.stops.join());
}
{
  let post = (): void => {};
  const h = harness(toldFirst, () => new Promise((r) => { post = () => r({ sent: true }); }));
  h.chat.onReady(h.run);
  const announcing = h.chat.announce();
  h.chat.onLine('Bo', 'stop');
  post();
  await announcing;
  check('told first: a stop word written before the notice is up is final', h.gate.closedFor === 'participant_refused' && h.stops.length === 1);
}
{
  const h = harness({ ...toldFirst, chatNotice: undefined } as Invocation);
  h.chat.onReady(h.run);
  await h.chat.announce();
  check('told first without a notice: nothing is captured and the bot leaves', h.gate.state === 'closed' && h.stops.length === 1);
}
{
  const h = harness(toldFirst, async () => ({ sent: true, via: 'test', unseen: true }));
  h.chat.onReady(h.run);
  await h.chat.announce();
  check('told first: a notice nobody saw in the chat does not open the gate', h.gate.closedFor === 'notice_not_posted' && h.stops.length === 1);
}
{
  const h = harness(toldFirst);
  h.chat.onReady(h.run);
  await h.chat.announce(false);
  check('told first: with no chat reader to hear a no, the gate closes', h.gate.state === 'closed' && h.stops.length === 1);
}
for (const [what, launch, sent, heard, seen] of [
  ['posted', inv, async () => ({ sent: true }), true, true],
  ['not posted', inv, async () => ({ sent: false, reason: 'unsupported_platform' }), true, false],
  ['posted, not seen in the chat', inv, async () => ({ sent: true, via: 'test', unseen: true }), true, false],
  ['posted, with nobody reading the chat', inv, async () => ({ sent: true }), false, false],
  ['posted first', toldFirst, async () => ({ sent: true }), true, true],
  ['posted first, with nobody reading the chat', toldFirst, async () => ({ sent: true }), false, false],
] as const) {
  const h = harness({ ...launch, chatNotice: 'Taking notes.' } as Invocation, sent);
  const said: boolean[] = [];
  await h.chat.announce(heard, (s) => said.push(s));
  await new Promise((r) => setTimeout(r, 0));
  check(`the notice is ${what}: whoever waits for it is told ${seen}`, said.join() === String(seen), said.join());
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nmeeting chat: all passed');
