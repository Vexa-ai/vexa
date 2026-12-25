/** A line that says no: the gate closes first, the bot stops, and the line is not kept. Run: npx tsx src/wiring/tests/meeting-chat.test.ts */
import type { ChatSender } from '../../capture/index.js';
import { readsChatFirst, type Invocation } from '../../config/index.js';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import { createRefusalGate } from '../../refusal/gate.js';
import { createOnePersonFilter } from '../../refusal/leave-one-out.js';
import { wireMeetingChat } from '../meeting-chat.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};
const inv = { platform: 'google_meet', chatStopWords: ['stop'] } as Invocation;
const toldFirst = { ...inv, chatNotice: 'Taking notes.', chatNoticeFirst: true } as Invocation;

function harness(launch = inv, sent: () => Promise<unknown> = async () => ({ sent: true })) {
  const published: string[] = [], stops: string[] = [], gate = createRefusalGate({ waiting: launch.chatNoticeFirst === true || readsChatFirst(launch) });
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
  h.chat.onReady(h.run);
  h.chat.letIn();
  h.chat.onLine('Bo', 'stop', { standing: true });
  check('a stop line that stood there before stops nothing, and is kept like any other', h.gate.state === 'open' && h.published.join() === 'Bo: stop');
  h.chat.onLine('Ada', 'from before', { standing: true, unkept: true });
  check('a line that is not to be kept is not published', h.published.length === 1);
  h.chat.onLine('Bo', 'stop', { standing: true, unkept: true, at: Date.now() + 1000 });
  check('one that is not to be kept still stops the bot when it was written after', h.stops.join() === 'chat_stop:stop closed');
}
{
  const h = harness(), logs: string[] = [], log = console.log;
  console.log = (m: string) => { logs.push(m); };
  h.chat.letIn();
  h.chat.onFirstLook(3);
  console.log = log;
  check('the first look is logged with its delay and the number of lines', logs.length === 1 && /\d\.\d s after the bot was let in, 3 line/.test(logs[0]), logs.join());
}
{
  const h = harness();
  check('before the bot is let in, no time to count from', h.chat.countsFrom === undefined);
  h.chat.letIn();
  check('a reader that judges lines itself gets the time with the slack', h.chat.countsFrom === h.chat.letInAt! - 5000, String(h.chat.countsFrom));
}
{
  let sent = 0;
  const h = harness(toldFirst, async () => { sent++; return { sent: true }; });
  const posted = await h.chat.noList();
  await h.chat.announce();
  check('a chat without a list: the notice goes out at once, and only once', posted && sent === 1 && h.gate.state === 'open', String(sent));
  check('with no notice there is nothing to post', await harness().chat.noList() === false);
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
{
  const readFirst = { platform: 'zoom', chatStopWords: ['stop'], chatReadFirst: true } as Invocation;
  const a = harness(readFirst);
  a.chat.onReady(a.run);
  a.chat.onLine('Ada', 'hello');
  check('read first: a line from before the chat is known to be readable is not kept', a.gate.state === 'waiting' && a.published.length === 0);
  await a.chat.announce();
  check('read first: a chat that can be read opens the gate, with no notice', a.gate.state === 'open' && a.stops.length === 0);
  a.chat.lost();
  check('read first: a chat that no longer can be closes it, and the bot leaves', a.stops.join() === 'chat_not_readable closed', a.stops.join());
  const b = harness(readFirst);
  await b.chat.announce(false);
  b.chat.onReady(b.run);
  check('read first: with no chat reader the bot leaves, saying why', b.gate.closedFor === 'chat_not_readable' && b.stops.join() === 'chat_not_readable closed');
  const c = harness(readFirst);
  c.chat.onReady(c.run);
  c.chat.onLine('Bo', 'stop');
  await c.chat.announce();
  check('read first: a stop word read before the gate opens is final', c.gate.closedFor === 'participant_refused' && c.stops.length === 1);
}
{
  const launch = { ...inv, chatNotice: 'Write "not me" to be left out.', chatStopWords: ['stop'], chatLeaveOutWords: ['not me'] } as Invocation;
  const gate = createRefusalGate({ onePersonAtATime: { filter: createOnePersonFilter } });
  gate.shown({ tMs: Date.now(), lit: [], unnamed: 0, tiles: ['Bo', 'Ada'] });
  const published: string[] = [], stops: string[] = [], forgotten: string[] = [], reported: string[] = [];
  const chat = wireMeetingChat(launch,
    { publish: async (seg: { speaker: string; text: string }) => { published.push(`${seg.speaker}: ${seg.text}`); } } as never,
    { send: async () => ({ sent: true, via: 'test' }) } as never, gate, (name) => forgotten.push(name),
    async (name) => { reported.push(name); throw new Error('not taken'); });
  chat.onReady({ stop: (_r: unknown, why?: string) => { stops.push(why ?? ''); } } as never);
  chat.letIn();
  chat.onLine('Bo', 'not me', { standing: true, unkept: true });
  check('leave out: a word from before the bot was let in leaves nobody out', !gate.isOut({ name: 'Bo' }) && gate.state === 'open');
  chat.onLine('Bo', 'before');
  chat.onLine('Bo', 'Not me!');
  chat.onLine('Bo', 'after');
  chat.onLine('Ada', 'hello');
  check('leave out: the bot stays, and nothing that person writes is published any more',
    published.join() === 'Bo: before,Ada: hello' && stops.length === 0, published.join());
  check('leave out: they are taken out of what is remembered', forgotten.join() === 'Bo' && gate.isOut({ name: 'Bo' }) && !gate.isOut({ name: 'Ada' }));
  chat.onLine('Cy', 'not me');
  check('leave out: for somebody the bot cannot tell apart it leaves', gate.state === 'closed' && stops.join() === 'chat_stop:not me', stops.join());
  check('leave out: both are named to the meetings API, so that what they said before is erased; a word from before names nobody',
    reported.join() === 'Bo,Cy', reported.join());
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nmeeting chat: all passed');
