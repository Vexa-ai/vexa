/**
 * A meeting taken by a worker entry's own backend (meeting-backend.ts): its own join and capture; the lane, the
 * speech-to-text, the sinks and the stop are the bot's.
 */
import type { Invocation } from '../config/index.js';
import { deriveMaxActiveMs, teeActs } from '../orchestrator/index.js';
import { createActDispatch } from '../orchestrator/act-dispatch.js';
import { createRefusalGate } from '../refusal/gate.js';
import { createBackendPipeline, pagelessControllers, type MeetingBackend } from './meeting-backend.js';
import { engineFor, type SessionParts, type WiredSession } from './session.js';

export function wireBackendMeeting(
  inv: Invocation,
  env: NodeJS.ProcessEnv,
  parts: SessionParts,
  backend: MeetingBackend,
): WiredSession {
  const { plane, health, language } = parts;
  // A backend has no chat to tell the meeting in: asked to tell it first, it lets nothing pass.
  const gate = createRefusalGate({ waiting: inv.chatNoticeFirst === true });
  const engine = engineFor(inv, parts, {
    gate,
    watch: (t) => health.deafLane.watch(t),
    channelKey: (channel) => backend.channelKey(channel),
  });
  console.log(`[bot] meeting backend: ${backend.name}`);
  if (inv.recordingEnabled) console.error(`[bot] ${backend.name}: recording was asked for, and this backend records nothing`);
  return {
    join: backend.join,
    pipeline: createBackendPipeline({
      backend, engine, gate, activity: health.activity, recordFault: (f) => health.sttFaults.record(f),
    }),
    acts: teeActs(plane.acts, {
      'in-meeting': createActDispatch(pagelessControllers(backend.name, plane.actAnswers)),
      'transcription-language': language.onAct,
    }),
    aloneness: health.aloneness,
    maxActiveMs: deriveMaxActiveMs(inv, health.aloneSilenceWindowMs, env),
  };
}
