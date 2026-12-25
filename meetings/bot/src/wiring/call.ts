/**
 * A call (#1783): no page and no admission. The bot joins the LiveKit room subscribe-only, hidden on this deployment's
 * server and seen on the user's own, which it reaches only through `livekit-guarded.ts`. Each participant's microphone
 * is its own channel, named by the participant, and so is the audio of a screen they share.
 * The room emptying ends the call `left_alone`.
 */
import type { Invocation } from '../config/index.js';
import { teeActs } from '../orchestrator/index.js';
import { createActDispatch } from '../orchestrator/act-dispatch.js';
import { callMaxActiveMs, createCallJoinDriver, createCallPipeline, createCallSource } from '../orchestrator/call/index.js';
import { guardLiveKitServer } from '../adapters/livekit-guarded.js';
import { createLiveKitRoom, type LiveKitSdk } from '../adapters/livekit-room.js';
import type { CallRoom } from '../orchestrator/call/room.js';
import { bounded } from '../orchestrator/bounded.js';
import { LEAVE_BOUND_MS } from '../orchestrator/teardown.js';
import { feedUntilRefused } from '../refusal/after-refusal.js';
import { createRefusalGate } from '../refusal/gate.js';
import { pagelessControllers } from './meeting-backend.js';
import { engineFor, sourceDrivenAloneness, type SessionParts, type WiredSession } from './session.js';

export async function wireCall(
  inv: Invocation, call: NonNullable<Invocation['call']>, parts: SessionParts, room?: CallRoom,
): Promise<WiredSession> {
  const { plane } = parts;
  const gate = createRefusalGate();
  const engine = engineFor(inv, parts, { gate });
  const aloneness = sourceDrivenAloneness();
  feedUntilRefused(gate, engine);
  const log = (m: string) => console.log(m);
  // Imported on demand, before the guard opens: only a call needs it.
  const sdk = room ? undefined : (await import('@livekit/rtc-node')) as unknown as LiveKitSdk;
  const guarded = call.ownServer ? await guardLiveKitServer({ url: call.url, allow: inv.meetingHostAllow, log }) : undefined;
  const source = createCallSource({
    room: room ?? createLiveKitRoom({
      sdk: sdk!, url: guarded?.url ?? call.url, token: call.token, log,
      screenShareAudio: call.screenShareAudio !== false,
    }),
    feed: (channel, name, pcm, tsMs, key) => gate.offer({ channel, name, nameSource: 'platform', key, pcm, tsMs }),
    onChoice: (key, out) => (out ? gate.leaveOut(key) : gate.letBackIn(key)),
    onEmpty: (why) => { console.log(`[bot] call: ${why}`); aloneness.fire(); },
    emptyGraceMs: (call.emptyGraceSec ?? 30) * 1000,
    firstJoinTimeoutMs: (call.firstJoinTimeoutSec ?? 300) * 1000,
    log,
  });
  console.log(`[bot] call: listening in room ${call.room} (cap ${call.maxDurationSec}s)`);
  return {
    join: createCallJoinDriver(),
    pipeline: createCallPipeline({ source: guarded ? { start: () => source.start(), stop: () => bounded(source.stop(), LEAVE_BOUND_MS).finally(() => guarded.close()) } : source, engine }),
    // Its language is set once, at the start.
    acts: teeActs(plane.acts, {
      'in-meeting': createActDispatch(pagelessControllers(inv.platform, plane.actAnswers, ['reconfigure'])),
    }),
    aloneness,
    maxActiveMs: callMaxActiveMs(inv),
    // Per channel: frames and seconds of audio the room delivered. No names: one may be of somebody who refused.
    logStats() {
      const { participants, speakers, ended } = source.stats();
      const byChannel = Object.values(speakers).map(({ name: _name, ...delivered }) => delivered);
      log(`[bot] call: speakers ${JSON.stringify({ participants, speakers: byChannel, ended })}`);
    },
  };
}
