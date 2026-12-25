/**
 * A meeting taken by a backend (sources/port.ts): its own join and capture; the lane, the speech-to-text, the sinks
 * and the stop are the bot's. A source that ends the meeting is heard even if it does so while the lane still starts.
 */
import type { Invocation } from '../config/index.js';
import { deriveMaxActiveMs, teeActs } from '../orchestrator/index.js';
import { createActDispatch } from '../orchestrator/act-dispatch.js';
import { createRefusalGate } from '../refusal/gate.js';
import type { MeetingBackend, Participant, SourceSound } from '../sources/port.js';
import { unavailableSource } from '../sources/unavailable.js';
import { createBackendPipeline, pagelessControllers } from './meeting-backend.js';
import { createSourceEnding } from './source-ending.js';
import { NOTICE_NOT_POSTED } from './meeting-chat.js';
import { recordingNotSupported } from '../recording/chunk-sink.js';
import { engineFor, type SessionParts, type WiredSession } from './session.js';

const SOUNDS: readonly SourceSound[] = ['per_person', 'mix'];

export function wireBackendMeeting(
  inv: Invocation,
  env: NodeJS.ProcessEnv,
  parts: SessionParts,
  given: MeetingBackend,
): WiredSession {
  const sound = given.sound ?? 'per_person';
  // No lane takes any other sound: such a meeting fails before anything joins. So does one to be transcribed with no
  // speech-to-text service to send its sound to.
  const backend = !SOUNDS.includes(sound) ? unavailableSource(given.name, 'sound_not_supported')
    : inv.transcribeEnabled !== false && !inv.transcriptionServiceUrl ? unavailableSource(given.name, 'transcription_not_configured', 'invalid')
    : given;
  const { plane, health, language } = parts;
  const people = new Map<number, Participant>();
  const keys = new Map<number, string>();      // fixed at a channel's first frame
  const channelKey = (channel: number): string => {
    const key = keys.get(channel) ?? people.get(channel)?.key ?? backend.channelKey(channel);
    keys.set(channel, key);
    return key;
  };
  const ending = createSourceEnding();
  // A backend has no chat to tell the meeting in: asked to tell it first, it lets nothing pass, and once its capture
  // has started it closes the gate and leaves, as a browser bot does when its notice cannot be posted.
  const gate = createRefusalGate({ waiting: inv.chatNoticeFirst === true });
  const engine = engineFor(inv, parts, {
    gate,
    sound: backend.sound ?? 'per_person',
    watch: (t) => health.deafLane.watch(t),
    channelKey,
  });
  let stop: ((why: string) => void) | undefined;
  let leaveFor: string | undefined;
  const cannotTell = (): void => {
    try { gate.closeAll('notice_not_posted'); } finally { leaveFor = NOTICE_NOT_POSTED; stop?.(leaveFor); }
  };
  const pipeline = createBackendPipeline({
    backend, engine, gate, channelKey, activity: health.activity, recordFault: (f) => health.sttFaults.record(f),
    people, onGap: (gap) => health.recordGap(gap), onEnded: ending.end,
  });
  console.log(`[bot] meeting backend: ${backend.name}`);
  if (inv.recordingEnabled) console.error(`[bot] ${backend.name}: recording was asked for, and this backend records nothing`);
  return {
    join: ending.watchRemoval(backend.join),
    pipeline: inv.chatNoticeFirst === true
      ? { start: async () => { try { await pipeline.start(); } finally { cannotTell(); } }, stop: (budgetMs?: number) => pipeline.stop(budgetMs) }
      : pipeline,
    acts: teeActs(plane.acts, {
      'in-meeting': createActDispatch(pagelessControllers(backend.name, plane.actAnswers)),
      'transcription-language': language.onAct,
    }),
    aloneness: ending.watchAloneness(health.aloneness),
    // Recording asked for here ends with a recording fault on the meeting, not only this log line.
    recording: inv.recordingEnabled ? recordingNotSupported(`${backend.name} records nothing`) : undefined,
    maxActiveMs: deriveMaxActiveMs(inv, health.aloneSilenceWindowMs, env),
    onReady(run) {
      stop = (why) => run.stop('stopped', why);
      if (leaveFor) stop(leaveFor);
    },
  };
}
