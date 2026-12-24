/**
 * A call (#1783): no page and no admission. The bot joins the LiveKit room hidden and subscribe-only; each
 * participant's microphone is its own channel, named by the participant, and so is the audio of a screen they share.
 * The room emptying ends the call `left_alone`.
 */
import type { Invocation } from '../config/index.js';
import { teeActs } from '../orchestrator/index.js';
import { createActDispatch } from '../orchestrator/act-dispatch.js';
import { callMaxActiveMs, createCallJoinDriver, createCallPipeline, createCallSource } from '../orchestrator/call/index.js';
import { createLiveKitRoom, type LiveKitSdk } from '../adapters/livekit-room.js';
import { pagelessControllers } from './meeting-backend.js';
import { engineFor, sourceDrivenAloneness, type SessionParts, type WiredSession } from './session.js';

export async function wireCall(inv: Invocation, call: NonNullable<Invocation['call']>, parts: SessionParts): Promise<WiredSession> {
  const { plane } = parts;
  const engine = engineFor(inv, parts);
  // Imported on demand: only a call needs it.
  const sdk = (await import('@livekit/rtc-node')) as unknown as LiveKitSdk;
  const aloneness = sourceDrivenAloneness();
  const source = createCallSource({
    room: createLiveKitRoom({
      sdk, url: call.url, token: call.token, log: (m) => console.log(m),
      screenShareAudio: call.screenShareAudio !== false,
    }),
    feed: (channel, name, pcm, tsMs) => engine.feedAudio(channel, name, pcm, tsMs),
    onEmpty: (why) => { console.log(`[bot] call: ${why}`); aloneness.fire(); },
    emptyGraceMs: (call.emptyGraceSec ?? 30) * 1000,
    firstJoinTimeoutMs: (call.firstJoinTimeoutSec ?? 300) * 1000,
    log: (m) => console.log(m),
  });
  console.log(`[bot] call: listening in room ${call.room} (cap ${call.maxDurationSec}s)`);
  return {
    join: createCallJoinDriver(),
    pipeline: createCallPipeline({ source, engine }),
    // Its language is set once, at the start.
    acts: teeActs(plane.acts, {
      'in-meeting': createActDispatch(pagelessControllers(inv.platform, plane.actAnswers, ['reconfigure'])),
    }),
    aloneness,
    maxActiveMs: callMaxActiveMs(inv),
    // Per channel, with no name: frames and seconds of audio the room delivered.
    logStats() {
      const { participants, speakers, ended } = source.stats();
      const byChannel = Object.values(speakers).map(({ name: _name, ...delivered }) => delivered);
      console.log(`[bot] call: speakers ${JSON.stringify({ participants, speakers: byChannel, ended })}`);
    },
  };
}
