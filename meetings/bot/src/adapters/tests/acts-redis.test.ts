/**
 * L3 — acts-redis adapter (redis pub/sub command ingress). OFFLINE, NO real redis.
 *
 * Injects a fake client that delivers raw JSON messages to the subscribed callback and asserts:
 *   • it SUBSCRIBEs the documented channel `bot_commands:meeting:{meetingId}`;
 *   • a real acts.v1 GOLDEN message (Act.leave.json) parses to an Act and reaches the handler;
 *   • the leave meeting-api sends (Act.leave-meeting.json) reaches it too;
 *   • a non-leave golden (Act.speak.json) also reaches the handler intact;
 *   • a malformed (non-JSON) message and an unknown-action message are IGNORED, not thrown,
 *     and never reach the handler;
 *   • the returned unsubscribe fn calls the client's unsubscribe;
 *   • a refused SUBSCRIBE is tried again with a growing pause, logged as commands not heard, and
 *     stops once the subscription is released.
 * Run: npx tsx src/adapters/tests/acts-redis.test.ts
 */
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRedisActsSource, type RedisActsClient } from '../acts-redis.js';
import { actsChannel, type Act } from '../../config/index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const HERE = dirname(fileURLToPath(import.meta.url));
const ACTS_GOLDEN = join(HERE, '..', '..', '..', '..', 'shared', 'contracts', 'acts.v1', 'golden');
const golden = (n: string): string => readFileSync(join(ACTS_GOLDEN, n), 'utf8');

/** A fake redis subscriber: captures the channel + listener so the test can DELIVER messages. */
function fakeClient() {
  let subscribedChannel: string | undefined;
  let listener: ((m: string) => void) | undefined;
  let unsubscribed = 0;
  const client: RedisActsClient = {
    subscribe(channel, cb) { subscribedChannel = channel; listener = cb; },
    unsubscribe() { unsubscribed++; },
  };
  return {
    client,
    get channel() { return subscribedChannel; },
    deliver: (m: string) => listener?.(m),
    get unsubscribed() { return unsubscribed; },
  };
}

async function main(): Promise<void> {
  // ── subscribes the documented channel ──
  {
    const fake = fakeClient();
    const src = createRedisActsSource({ client: fake.client, meetingId: 42 });
    src.subscribe(() => {});
    check('subscribe: channel = bot_commands:meeting:42', fake.channel === actsChannel(42), fake.channel);
    check('subscribe: channel matches documented format', fake.channel === 'bot_commands:meeting:42', fake.channel);
  }

  // ── a real acts.v1 golden (leave) reaches the handler as a parsed Act ──
  {
    const fake = fakeClient();
    const received: Act[] = [];
    const src = createRedisActsSource({ client: fake.client, meetingId: 42 });
    src.subscribe((a) => { received.push(a); });
    fake.deliver(golden('Act.leave.json'));
    await new Promise((r) => setImmediate(r)); // let the async handler dispatch settle
    check('leave: one act reached the handler', received.length === 1, String(received.length));
    check('leave: parsed to { action: leave }', received[0]?.action === 'leave', JSON.stringify(received[0]));
  }

  // ── the leave meeting-api sends, which names its meeting, reaches the handler too ──
  {
    const fake = fakeClient();
    const received: Act[] = [];
    const src = createRedisActsSource({ client: fake.client, meetingId: 42 });
    src.subscribe((a) => { received.push(a); });
    fake.deliver(golden('Act.leave-meeting.json'));
    await new Promise((r) => setImmediate(r));
    check('leave with a meeting_id: reached the handler whole',
      JSON.stringify(received) === JSON.stringify([JSON.parse(golden('Act.leave-meeting.json'))]), JSON.stringify(received));
  }

  // ── a non-leave golden (speak) reaches the handler intact ──
  {
    const fake = fakeClient();
    const received: Act[] = [];
    const src = createRedisActsSource({ client: fake.client, meetingId: 42 });
    src.subscribe((a) => { received.push(a); });
    fake.deliver(golden('Act.speak.json'));
    await new Promise((r) => setImmediate(r));
    check('speak: reached the handler', received.length === 1 && received[0]?.action === 'speak', JSON.stringify(received[0]));
    check('speak: text carried through', (received[0] as { text?: string })?.text === 'Joining now — one moment.');
  }

  // ── malformed + unknown messages are IGNORED, never thrown, never delivered ──
  {
    const fake = fakeClient();
    const received: Act[] = [];
    const src = createRedisActsSource({ client: fake.client, meetingId: 42 });
    src.subscribe((a) => { received.push(a); });
    let threw = false;
    try {
      fake.deliver('not json {');                                  // malformed
      fake.deliver(JSON.stringify({ action: 'frobnicate' }));      // unknown action
      fake.deliver(JSON.stringify({ no: 'action' }));              // missing discriminator
      fake.deliver('null');                                        // valid JSON, not an object
    } catch { threw = true; }
    await new Promise((r) => setImmediate(r));
    check('garbage: nothing thrown out of the message path', threw === false);
    check('garbage: nothing reached the handler', received.length === 0, String(received.length));
  }

  // ── the unsubscribe fn tears the subscription down ──
  {
    const fake = fakeClient();
    const src = createRedisActsSource({ client: fake.client, meetingId: 42 });
    const unsub = src.subscribe(() => {});
    unsub();
    await new Promise((r) => setImmediate(r));
    check('unsubscribe: client.unsubscribe called', fake.unsubscribed === 1, String(fake.unsubscribed));
  }

  // ── a refused SUBSCRIBE is tried again until it holds, and the log says commands were not heard ──
  {
    let tries = 0;
    let listener: ((m: string) => void) | undefined;
    const client: RedisActsClient = {
      async subscribe(_channel, cb) {
        tries++;
        if (tries <= 2) throw new Error('NOPERM this user has no permissions to access the channel');
        listener = cb;
      },
    };
    const pauses: number[] = [];
    const logged: string[] = [];
    const realError = console.error;
    console.error = (...a: unknown[]) => { logged.push(a.map(String).join(' ')); };
    const received: Act[] = [];
    try {
      const src = createRedisActsSource({
        client, meetingId: 42, sleep: async (ms) => { pauses.push(ms); },
      });
      src.subscribe((a) => { received.push(a); });
      for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r));
      listener?.(golden('Act.leave.json'));
      await new Promise((r) => setImmediate(r));
    } finally {
      console.error = realError;
    }
    check('subscribe retry: tried until it held', tries === 3, String(tries));
    check('subscribe retry: the pause grows', JSON.stringify(pauses) === '[500,1000]', JSON.stringify(pauses));
    check('subscribe retry: a leave sent afterwards is heard', received.length === 1 && received[0]?.action === 'leave',
      JSON.stringify(received));
    check('subscribe retry: each failure says commands are not heard',
      logged.filter((l) => l.includes('commands are not heard')).length === 2, JSON.stringify(logged));
    check('subscribe retry: the recovery is logged', logged.some((l) => l.includes('commands are heard again')),
      JSON.stringify(logged));
  }

  // ── a SUBSCRIBE that keeps failing: the first failures are logged, then about one line a minute ──
  {
    let tries = 0;
    const client: RedisActsClient = {
      async subscribe() { tries++; if (tries <= 40) throw new Error('NOPERM this user has no permissions to access the channel'); },
    };
    const logged: string[] = [];
    let waited = 0;
    const realError = console.error;
    console.error = (...a: unknown[]) => { logged.push(a.map(String).join(' ')); };
    try {
      const src = createRedisActsSource({ client, meetingId: 42, sleep: async (ms) => { waited += ms; } });
      src.subscribe(() => {});
      for (let i = 0; i < 200; i++) await new Promise((r) => setImmediate(r));
    } finally {
      console.error = realError;
    }
    const failedLines = logged.filter((l) => l.includes('commands are not heard'));
    const minutes = Math.ceil(waited / 60_000);
    check('thin log: tried until it held', tries === 41, String(tries));
    check('thin log: the first three failures are each logged', failedLines.slice(0, 3).every((l) => !l.includes('more failed')),
      JSON.stringify(failedLines.slice(0, 3)));
    check('thin log: then about one line a minute, not one per try',
      failedLines.length < 40 && failedLines.length <= 3 + minutes, `${failedLines.length} lines over ${waited} ms`);
    check('thin log: a later line counts the failures it stands for', failedLines.slice(3).every((l) => l.includes('more failed since the last line')),
      JSON.stringify(failedLines.slice(3)));
    check('thin log: the recovery is logged', logged.some((l) => l.includes('commands are heard again')));
  }

  // ── once the subscription is released, a failing SUBSCRIBE is not tried again ──
  {
    let tries = 0;
    let unsubscribed = 0;
    const client: RedisActsClient = {
      async subscribe() { tries++; throw new Error('connection closed'); },
      unsubscribe() { unsubscribed++; },
    };
    let wake: () => void = () => {};
    const realError = console.error;
    console.error = () => {};
    try {
      const src = createRedisActsSource({
        client, meetingId: 42, sleep: () => new Promise<void>((r) => { wake = r; }),
      });
      const unsub = src.subscribe(() => {});
      for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
      unsub();
      wake();
      for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
    } finally {
      console.error = realError;
    }
    check('released: no try after the release', tries === 1, String(tries));
    check('released: client.unsubscribe called', unsubscribed === 1, String(unsubscribed));
  }

  if (failed) { console.error(`\n❌ acts-redis (L3): ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ acts-redis (L3): subscribes bot_commands:meeting:{id}, routes acts.v1 goldens through parseAct to the handler, ignores malformed/unknown messages.');
}

void main();
