/**
 * The one way the bot opens a long-lived Redis connection: it stops reconnecting once the session is over, logs
 * connection errors instead of throwing them, and connects on first use.
 */
import { createClient } from 'redis';
import { makeLazyConnect, type LazyConnect } from './redis-lazy-connect.js';
import { botReconnectStrategy, type SessionEnd } from './redis-session-end.js';

/** What every client factory of the bot takes. */
export interface BotRedisOptions {
  /** Ended when the session is over; omitted, the client reconnects as node-redis does by default. */
  session?: Pick<SessionEnd, 'ended'>;
}

/** Open one connection. `label` names it in error logs: `transcript`, `acts`, `voice note`. */
export function openBotRedis(
  redisUrl: string, label: string, opts: BotRedisOptions = {},
): { client: ReturnType<typeof createClient>; lazy: LazyConnect } {
  const client = createClient({ url: redisUrl, socket: { reconnectStrategy: botReconnectStrategy(opts.session) } });
  // node-redis emits 'error' events; without a listener an unreachable server throws unhandled.
  client.on('error', (err: unknown) => {
    console.error(`[bot] redis (${label}) error: ${(err as Error)?.message ?? String(err)}`);
  });
  return { client, lazy: makeLazyConnect(client) };
}
