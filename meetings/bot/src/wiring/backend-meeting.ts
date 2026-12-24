/**
 * A meeting taken by a backend (sources/port.ts): its own join and capture; the lane, the speech-to-text, the sinks
 * and the stop are the bot's. A source that ends the meeting is heard even if it does so while the lane still starts.
 */
import { readsChatFirst, type Invocation } from '../config/index.js';
import { deriveMaxActiveMs, teeActs } from '../orchestrator/index.js';
import { createActDispatch } from '../orchestrator/act-dispatch.js';
import { createRefusalGate } from '../refusal/gate.js';
import type { MeetingBackend, Participant, SourceSound } from '../sources/port.js';
import { unavailableSource } from '../sources/unavailable.js';
import { createBackendPipeline, neverJoins, pagelessControllers } from './meeting-backend.js';
import { CHAT_NOT_READABLE } from './meeting-chat.js';
import { createSourceEnding } from './source-ending.js';
import { engineFor, type SessionParts, type WiredSession } from './session.js';

const SOUNDS: readonly SourceSound[] = ['per_person', 'mix'];

export function wireBackendMeeting(
  inv: Invocation,
  env: NodeJS.ProcessEnv,
  parts: SessionParts,
  given: MeetingBackend,
): WiredSession {
  const sound = given.sound ?? 'per_person';
  // No lane takes any other sound: such a meeting fails before anything joins.
  const backend = SOUNDS.includes(sound) ? given : unavailableSource(given.name, 'sound_not_supported');
  const { plane, telemetry, health, language } = parts;
  const people = new Map<number, Participant>();
  const keys = new Map<number, string>();      // fixed at a channel's first frame
  const channelKey = (channel: number): string => {
    const key = keys.get(channel) ?? people.get(channel)?.key ?? backend.channelKey(channel);
    keys.set(channel, key);
    return key;
  };
  const ending = createSourceEnding();
  // A backend has no chat: asked to tell the meeting first, it lets nothing pass, and asked to read the chat first, it
  // does not join.
  const unread = readsChatFirst(inv);
  const gate = createRefusalGate({ waiting: inv.chatNoticeFirst === true || unread });
  telemetry.dropTapeUnlessOpen(gate);
  const engine = engineFor(inv, parts, {
    gate,
    sound: backend.sound ?? 'per_person',
    watch: (t) => health.deafLane.watch(t),
    channelKey,
  });
  console.log(`[bot] meeting backend: ${backend.name}`);
  if (inv.recordingEnabled) console.error(`[bot] ${backend.name}: recording was asked for, and this backend records nothing`);
  return {
    join: ending.watchRemoval(unread ? neverJoins(backend.join) : backend.join),
    pipeline: createBackendPipeline({
      backend, engine, gate, channelKey, activity: health.activity, recordFault: (f) => health.sttFaults.record(f),
      people, onGap: (gap) => health.recordGap(gap), onEnded: ending.end,
    }),
    acts: teeActs(plane.acts, {
      'in-meeting': createActDispatch(pagelessControllers(backend.name, plane.actAnswers)),
      'transcription-language': language.onAct,
    }),
    aloneness: ending.watchAloneness(health.aloneness),
    maxActiveMs: deriveMaxActiveMs(inv, health.aloneSilenceWindowMs, env),
    onReady: (run) => { if (unread) run.stop('stopped', CHAT_NOT_READABLE); },
  };
}
