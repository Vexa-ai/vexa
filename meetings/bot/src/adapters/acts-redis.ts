/**
 * acts.v1 ingress ADAPTER — redis pub/sub subscriber.
 *
 * Implements the `ActsSource` port. SUBSCRIBEs to the meeting's command bus
 * `bot_commands:meeting:{meetingId}` (the channel `actsChannel(meetingId)` already defines in
 * contracts.ts), JSON.parses each message, runs it through the bot's existing `parseAct`
 * narrowing (so off-contract / unknown-action messages are IGNORED, never thrown), and calls
 * `handler(act)` for every recognized Act.
 *
 * L3-testable via an INJECTED minimal `client` ({ subscribe, unsubscribe? }) — no real redis.
 * The factory `redisActsClientFrom(url)` wraps a node-redis v4 SUBSCRIBER connection.
 */
import { actsChannel, parseAct, type Act } from '../config/index.js';
import type { ActsSource } from '../orchestrator/ports.js';
import { openBotRedis, type BotRedisOptions } from './redis-client.js';

/** The minimal subscriber surface the source needs — injected so the adapter is offline-provable.
 *  `subscribe(channel, cb)` delivers each raw message string to `cb`. */
export interface RedisActsClient {
  subscribe(channel: string, cb: (message: string) => void): void | Promise<void>;
  /** Best-effort unsubscribe / teardown; optional. */
  unsubscribe?(channel?: string): void | Promise<void>;
}

export interface RedisActsSourceOptions {
  client: RedisActsClient;
  /** The meeting id whose command channel to subscribe to. */
  meetingId: string | number;
  /** The first pause (ms) before a failed SUBSCRIBE is tried again; doubles after each failure. Default 500 ms. */
  retryMs?: number;
  /** The longest pause between tries. Default 10 s. */
  maxRetryMs?: number;
  /** Sleep impl (injected so the test runs instantly). Default real setTimeout. */
  sleep?: (ms: number) => Promise<void>;
}

const realSleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

/** The failures of a SUBSCRIBE logged one by one; after them, one line per `FAILURE_LOG_EVERY_MS` of trying. */
const FAILURES_LOGGED = 3;
const FAILURE_LOG_EVERY_MS = 60_000;

/** Build the live acts source. `subscribe(handler)` SUBSCRIBEs the meeting's command channel
 *  and dispatches each schema-recognized Act to `handler`; returns an unsubscribe fn. A
 *  malformed / unknown message is logged + dropped — it never throws out of the message path.
 *  A SUBSCRIBE that fails is tried again, with a growing pause, until it succeeds or the returned
 *  fn is called: until then the bot hears no command, which the log says at the first failures and then
 *  about once a minute. */
export function createRedisActsSource(opts: RedisActsSourceOptions): ActsSource {
  const { client, meetingId, retryMs = 500, maxRetryMs = 10_000, sleep = realSleep } = opts;
  const channel = actsChannel(meetingId);

  function subscribe(handler: (act: Act) => void | Promise<void>): () => void {
    const onMessage = (message: string): void => {
      let decoded: unknown;
      try {
        decoded = JSON.parse(message);
      } catch {
        console.error(`[bot] acts.v1: dropped non-JSON message on ${channel}`);
        return;
      }
      const act = parseAct(decoded);
      if (!act) return; // off-contract or unknown action → ignored (acts.v1 README)
      void Promise.resolve(handler(act)).catch((e) => {
        console.error(`[bot] acts.v1: handler for '${act.action}' rejected: ${String(e)}`);
      });
    };

    let stopped = false;
    let sending = false;
    const release = (): void => {
      void Promise.resolve()
        .then(() => client.unsubscribe?.(channel))
        .catch(() => { /* best-effort teardown */ });
    };

    // The port returns a sync unsubscribe fn, so the tries run beside the caller and never throw.
    async function subscribeUntilHeard(): Promise<void> {
      let pause = retryMs;
      let sinceLogMs = 0;
      let unlogged = 0;
      for (let failures = 0; !stopped; failures++) {
        sending = true;
        try {
          await client.subscribe(channel, onMessage);
          sending = false;
          // Released while the SUBSCRIBE was on its way: undo it now that it holds.
          if (stopped) release();
          else if (failures > 0) console.error(`[bot] acts.v1: subscribed to ${channel} after ${failures} failed tries; commands are heard again`);
          return;
        } catch (e) {
          sending = false;
          if (stopped) return;
          if (failures < FAILURES_LOGGED || sinceLogMs >= FAILURE_LOG_EVERY_MS) {
            const more = unlogged > 0 ? ` (${unlogged} more failed since the last line)` : '';
            console.error(`[bot] acts.v1: subscribe to ${channel} failed: ${String(e)}${more}; commands are not heard until it succeeds (again in ${pause} ms)`);
            sinceLogMs = 0;
            unlogged = 0;
          } else {
            unlogged++;
          }
        }
        await sleep(pause);
        sinceLogMs += pause;
        pause = Math.min(pause * 2, maxRetryMs);
      }
    }
    void subscribeUntilHeard();

    return () => {
      stopped = true;
      if (!sending) release();
    };
  }

  return { subscribe };
}

/** A live acts client that also exposes connect/quit so the composition root can lazily
 *  connect and tear down. */
export type LiveRedisActsClient = RedisActsClient & {
  connect(): Promise<void>;
  quit(): Promise<void>;
};

/** Wrap a node-redis v4 SUBSCRIBER connection into the minimal `RedisActsClient`. A subscriber
 *  needs its own dedicated connection (v4 reserves a subscribed client for pub/sub), so this is
 *  a separate client from the transcript writer. Connects lazily on first subscribe. */
export function redisActsClientFrom(redisUrl: string, opts: BotRedisOptions = {}): LiveRedisActsClient {
  const { client, lazy } = openBotRedis(redisUrl, 'acts', opts);
  return {
    async subscribe(channel, cb) {
      await lazy.ensure();
      // node-redis v4: subscribe(channel, listener) — listener receives the message string.
      await client.subscribe(channel, (message: string) => cb(message));
    },
    async unsubscribe(channel) {
      if (client.isOpen) await client.unsubscribe(channel);
    },
    async connect() {
      await lazy.ensure();
    },
    async quit() {
      await lazy.quit();
    },
  };
}
