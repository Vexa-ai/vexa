/**
 * The order in which a Google Meet meeting is told, by the parts a real meeting is wired with: the page says who is there
 * before the first notice is posted, a recording does not wait for that notice unless the meeting must be told first, and a
 * launch without live sound posts its notice as before, with no look at who joins.
 * Run: tsx src/wiring/tests/notice-order.test.ts
 */
import type { ChatSender } from '../../capture/index.js';
import type { Invocation } from '../../config/index.js';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/activity-tap.js';
import { createParticipantAudio, type ParticipantAudio } from '../../participant-audio/index.js';
import type { BotRecordingSink } from '../../recording/chunk-sink.js';
import { recordingUntilRefused } from '../../refusal/after-refusal.js';
import { createRefusalGate } from '../../refusal/gate.js';
import type { BotPipeline } from '../../transcription/index.js';
import { livePipelineFor } from '../browser-meeting.js';
import { wireMeetingChat } from '../meeting-chat.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

const NOTICE = 'This meeting is transcribed. Write stop to end it.';

interface Setup { live: boolean; first: boolean; peopleWaitMs?: number }

/** One meeting, started as the bot starts it once it is let in. `events` keeps what happened, in order. */
async function meeting({ live, first, peopleWaitMs = 30_000 }: Setup) {
  const events: string[] = [];
  const inv = {
    platform: 'google_meet', botName: 'Bot', nativeMeetingId: 'abc-defg-hij', chatNotice: NOTICE, chatStopWords: ['stop'],
    chatNoticeFirst: first, recordingEnabled: true,
    ...(live ? { participantAudio: { url: 'wss://sound.example.com/', secret: 'test-secret-test-secret-test-secret' } } : {}),
  } as unknown as Invocation;
  const calls = new Map<string, (...args: unknown[]) => unknown>();
  const page = {
    exposeFunction: async (name: string, fn: (...args: unknown[]) => unknown) => {
      calls.set(name, fn);
      if (name === '__vexaRecordingChunk') events.push('recording');
    },
    evaluate: async () => true,                       // the chat is read
    on() {}, async close() {}, async bringToFront() {},
  };
  const sender: ChatSender = {
    async send(text: string) {
      events.push(text === NOTICE ? 'notice' : 'line');
      return { sent: true, via: 'test' };
    },
  } as ChatSender;
  const gate = createRefusalGate({ waiting: first });
  const chat = wireMeetingChat(inv, { async publish() {} } as never, sender, gate);
  const recording = recordingUntilRefused(
    { chunk() {}, startFailed() {}, async close() {}, report: () => undefined } as unknown as BotRecordingSink, gate);
  const engine = new Proxy({}, { get: (_t, name) => (name === 'hintCounters' ? undefined : async () => {}) }) as BotPipeline;
  const parts = { telemetry: { sink: undefined }, health: { activity: createRemoteAudioActivityTap(), retainedContext: undefined } };
  let feed: ParticipantAudio | undefined;
  const feedFor: Parameters<typeof livePipelineFor>[11] = (i, g, access) => {
    const made = createParticipantAudio(i, g, access, {
      dial: () => new Promise(() => {}),             // the receiver never answers: nothing leaves the test
      log: () => {}, peopleWaitMs, joinings: { quietMs: 20, busyQuietMs: 20, apartMs: 0, retryMs: 20, tickMs: 5 },
    });
    feed = made && {
      ...made,
      people(seen: { arrivals: number; readable: boolean }) { events.push(`people ${seen.arrivals}${seen.readable ? '' : ' unseen'}`); made.people(seen); },
      notice(seen: boolean) { events.push(`stands ${seen}`); made.notice(seen); },
    };
    return feed;
  };
  const pipeline = livePipelineFor(inv, page as never, engine, recording, chat, sender, gate, parts as never, () => {}, [],
    undefined, feedFor);
  let started = false;
  const start = pipeline.start().then(() => { started = true; events.push('started'); });
  /** What the page shows: `arrivals` joinings seen, and whether it can see them. */
  const page_says = async (arrivals: number, readable = true) => {
    await calls.get('__vexaPeople')?.(arrivals, readable);
    await sleep(60);
  };
  await sleep(60);
  return { events, page_says, start, started: () => started, looks: () => calls.has('__vexaPeople'), feed: () => feed, gate };
}

const count = (events: string[], what: string) => events.filter((e) => e === what).length;

{
  const m = await meeting({ live: true, first: false });
  check('live sound: the page is asked who joins', m.looks());
  check('… the recording starts without waiting for the notice', m.started() && m.events.includes('recording'), m.events);
  check('… and no notice goes out before the page said who is there', count(m.events, 'notice') === 0, m.events);
  await m.page_says(2);
  check('… who is there is noted before the first notice', m.events.indexOf('people 2') >= 0
    && m.events.indexOf('people 2') < m.events.indexOf('notice'), m.events);
  check('… the notice stands, and those people need no second one', count(m.events, 'notice') === 1 && m.events.includes('stands true'),
    m.events);
  await m.page_says(3);
  check('… somebody who joins after it gets a notice of their own', count(m.events, 'notice') === 2, m.events);
}
{
  const m = await meeting({ live: true, first: true });
  check('told first: nothing is recorded or posted before the page said who is there',
    !m.started() && !m.events.includes('recording') && count(m.events, 'notice') === 0, m.events);
  await m.page_says(2);
  await m.start;
  check('… then the notice goes out, the gate opens and the recording starts, in that order',
    m.gate.state === 'open' && m.events.indexOf('people 2') < m.events.indexOf('notice')
    && m.events.indexOf('notice') < m.events.indexOf('recording'), m.events);
  check('… and one notice is enough for whoever was there', count(m.events, 'notice') === 1, m.events);
}
{
  const m = await meeting({ live: true, first: false, peopleWaitMs: 400 });
  await m.page_says(1, false);
  check('a page that cannot tell who is there holds the notice only for a while', count(m.events, 'notice') === 0, m.events);
  await sleep(500);
  check('… then posts it anyway', count(m.events, 'notice') === 1, m.events);
  check('… and the recording never waited for it', m.events.indexOf('recording') < m.events.indexOf('notice'), m.events);
}
for (const first of [false, true]) {
  const m = await meeting({ live: false, first });
  await m.start;
  check(`no live sound${first ? ', told first' : ''}: the page is not asked who joins, and the notice goes out at once`,
    !m.looks() && m.feed() === undefined && count(m.events, 'notice') === 1 && m.events.includes('recording'), m.events);
  if (first) check('… before the recording', m.events.indexOf('notice') < m.events.indexOf('recording'), m.events);
}
process.exit(failed ? 1 : 0);
