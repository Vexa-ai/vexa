/**
 * The bot's channels to the control plane: status reports out (lifecycle.v1), transcript out (transcript.v1), commands
 * in (acts.v1), and the probe used when the first report cannot be delivered.
 *
 * Building a redis client does not connect it: an unreachable redis shows at the first publish or subscribe, and the
 * meeting then ends in a clean `failed`.
 */
import { createClient } from 'redis';
import type { Invocation, LifecycleEvent } from '../config/index.js';
import type { ActReport, ActsSource, ChatSendReport, ControlPlaneProbe, LifecycleSink } from '../orchestrator/ports.js';
import { createHttpLifecycleSink } from '../adapters/lifecycle-http.js';
import { createRedisTranscriptSink, redisTranscriptClientFrom } from '../adapters/transcript-redis.js';
import { createRedisActsSource, redisActsClientFrom } from '../adapters/acts-redis.js';
import { createSessionEnd, type SessionEnd } from '../adapters/redis-session-end.js';
import { createSignInEvidence, observeLifecycle } from '../session/sign-in-evidence.js';
import type { HotLaunch } from '../hot/env.js';
import { stampHotReport, type HotStamp } from './hot-stamp.js';

export interface ControlPlane {
  /** HTTP to meeting-api when a callback URL is set, the console otherwise. */
  lifecycle: LifecycleSink;
  transcript: ReturnType<typeof createRedisTranscriptSink>;
  acts: ActsSource;
  /** What became of a command goes back on the transcript's signed stream. */
  actAnswers: { report(r: ChatSendReport): Promise<void>; answer(r: ActReport): Promise<void> };
  /** Only under a control plane (a callback URL is set): the first `joining` report must then arrive, and if the
   *  callback is unreachable redis is probed before the join is refused (#530). */
  reachability?: ControlPlaneProbe;
  /** Whether the bot got past sign-in: only then does a signed-in bot write its profile back. */
  signIn: ReturnType<typeof createSignInEvidence>;
  hot: HotStamp;
  /** Every client stops reconnecting once this has ended: meeting-api removes this bot's Redis user on the terminal
   *  callback, and a client that kept retrying would never let the bot exit. */
  redisSession: SessionEnd;
  /** One more connection to quit with the others. */
  alsoQuit(client: { quit(): Promise<unknown> }): void;
  /** Quit every redis connection. Best-effort: they may never have connected. */
  close(): Promise<void>;
}

export function wireControlPlane(inv: Invocation, hotLaunch: HotLaunch): ControlPlane {
  const lifecycleSink: LifecycleSink = inv.meetingApiCallbackUrl
    ? createHttpLifecycleSink({ callbackUrl: inv.meetingApiCallbackUrl, token: inv.token })
    : consoleLifecycleSink();
  const signIn = createSignInEvidence();
  const observed = observeLifecycle(lifecycleSink, (status) => signIn.observe(status));
  const hot = stampHotReport(observed, hotLaunch, { underControlPlane: !!inv.meetingApiCallbackUrl });

  const meetingId = meetingChannelId(inv);
  const redisSession = createSessionEnd();
  const transcriptClient = redisTranscriptClientFrom(inv.redisUrl, { session: redisSession });
  const actsClient = redisActsClientFrom(inv.redisUrl, { session: redisSession });
  const transcript = createRedisTranscriptSink({
    client: transcriptClient,
    meetingId,
    nativeMeetingId: inv.nativeMeetingId,
    token: inv.token,
    // Teams' CSRC lanes need the complete per-speaker pending snapshot; every other platform sends segments.
    liveEnvelope: inv.platform === 'teams' ? 'speaker-snapshot' : 'segment',
  });
  const connections: Array<{ quit(): Promise<unknown> }> = [transcriptClient, actsClient];

  return {
    lifecycle: hot.sink,
    transcript,
    acts: createRedisActsSource({ client: actsClient, meetingId }),
    actAnswers: { report: (r) => transcript.chatSendResult(r), answer: (r) => transcript.actResult(r) },
    reachability: inv.meetingApiCallbackUrl ? { probeSecondary: () => pingRedis(inv.redisUrl) } : undefined,
    signIn,
    hot,
    redisSession,
    alsoQuit(client) { connections.push(client); },
    async close() {
      for (const client of connections) await client.quit().catch(() => { /* best-effort */ });
    },
  };
}

/** The meeting id that keys the redis transcript/acts channels (0.11 control-plane convention:
 *  the numeric `meeting_id`). Falls back to the platform native id / connection id when the
 *  numeric id is absent (e.g. self-host paths), so the channels are always well-formed. */
function meetingChannelId(inv: Invocation): string | number {
  return inv.meeting_id ?? inv.nativeMeetingId ?? inv.connectionId ?? 'session';
}

/** A lifecycle sink that only logs: used without a callback URL, and before the invocation is valid. */
export function consoleLifecycleSink(): LifecycleSink {
  return { async emit(e: LifecycleEvent) { console.log(`[bot] lifecycle.v1 ${e.status}${e.completion_reason ? ` (${e.completion_reason})` : ''}${e.failure_stage ? ` @${e.failure_stage}` : ''}`); } };
}

/**
 * Probe the SECONDARY control-plane channel (redis) for the reachability gate (#530). A fresh,
 * short-lived connection with a bounded connect timeout and NO reconnection — a single yes/no on
 * whether redis answers a PING. Never throws: any fault resolves to `false` (unreachable). Uses a
 * throwaway client (not the lazy transcript/acts clients) so the probe can't disturb their state.
 */
async function pingRedis(redisUrl: string, timeoutMs = 3000): Promise<boolean> {
  const client = createClient({ url: redisUrl, socket: { connectTimeout: timeoutMs, reconnectStrategy: false } });
  client.on('error', () => { /* swallow — the probe's verdict is the return value, not a throw */ });
  try {
    await client.connect();
    const pong = await client.ping();
    return pong === 'PONG';
  } catch {
    return false;
  } finally {
    await client.disconnect().catch(() => { /* best-effort */ });
  }
}
