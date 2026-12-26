/**
 * What watches a running meeting: the record of remote audio, the aloneness monitor, the watch for a deaf
 * transcription lane, who was in the room, and the faults that the meeting's last event reports.
 *
 * It is built before the browser and the lane exist, so the one capture repair and the engine are given later.
 */
import type { Invocation } from '../config/index.js';
import type { SecondEntryReport } from '../join/second-entry.js';
import type { AlonenessSource } from '../orchestrator/ports.js';
import {
  captureFaultLeaveFault, createDeafLaneMonitor, createRemoteAudioActivityTap, createSilenceAlonenessSource,
  deafLaneFault, resolveAloneSilenceWindowMs, resolveNeverHeardWindowMs, resolvePeopleStillHereWindowMs, type DeafLaneMonitor,
  type RemoteAudioActivityTap,
} from '../orchestrator/aloneness/index.js';
import {
  createRetainedContextCollector, retainsParticipants, type RetainedContextCollector,
} from '../orchestrator/retained-context.js';
import {
  audioLevelsReport, createSttFaultReporter, describeGaps, mergeDegraded, transcriptGapsReport, type BotPipeline,
  type MissingRange, type SttFaultReporter,
} from '../transcription/index.js';
import { createRoomLine } from './room-line.js';

/** A source that flaps must not grow the list without end; the terminal event carries fewer anyway. */
const MAX_SOURCE_GAPS = 500;

export interface MeetingHealth {
  activity: RemoteAudioActivityTap;
  aloneness: AlonenessSource;
  aloneSilenceWindowMs: number;
  deafLane: DeafLaneMonitor;
  sttFaults: SttFaultReporter;
  /** Who was in the room and who was shown speaking, for a deployment that keeps it. */
  retainedContext?: RetainedContextCollector;
  /** The engine that runs: asked where the audio went, and what it never transcribed. */
  setEngine(engine: BotPipeline): void;
  /** Give the aloneness monitor its one repair: restart the page's capture. */
  setCaptureRepair(restart: () => void): void;
  /** Where to read whether the bot entered the call a second time, and why. */
  setSecondEntry(read: () => SecondEntryReport | undefined): void;
  /** Sound the source says it lost before it reached the lane. */
  recordGap(range: MissingRange): void;
  /** What degraded the meeting, for the terminal event: a recording that holds nothing, the speech-to-text faults,
   *  every stretch of audio a lane will never transcribe, and how loud the call was (numbers only). */
  degraded(recording?: { report(): Record<string, unknown> | undefined }): Record<string, unknown> | undefined;
  stop(): void;
}

export function wireMeetingHealth(inv: Invocation, env: NodeJS.ProcessEnv): MeetingHealth {
  const sttFaults = createSttFaultReporter();
  const retainedContext = retainsParticipants(env) ? createRetainedContextCollector({
    selfName: inv.botName,
    source: inv.platform === 'teams' ? 'dom-outline' : 'dom-active',
    oneAtATime: inv.platform === 'zoom',
  }) : undefined;
  const room = createRoomLine(createRemoteAudioActivityTap());
  const { activity } = room;
  const stopRoomLine = room.start();
  let engine: BotPipeline | undefined;
  const sourceGaps: MissingRange[] = [];
  let restartCapture: (() => void) | undefined;
  let secondEntry: () => SecondEntryReport | undefined = () => undefined;

  const aloneSilenceWindowMs = resolveAloneSilenceWindowMs(inv.automaticLeave?.everyoneLeftTimeout, env);
  const neverHeardWindowMs = resolveNeverHeardWindowMs(
    inv.platform, inv.automaticLeave?.everyoneLeftTimeout, aloneSilenceWindowMs, env, undefined, !!inv.source);
  const peopleStillHereWindowMs = resolvePeopleStillHereWindowMs(
    inv.automaticLeave?.everyoneLeftTimeout, aloneSilenceWindowMs, env);
  const aloneness = createSilenceAlonenessSource({
    activity,
    windowMs: aloneSilenceWindowMs,
    neverHeardWindowMs,
    peopleStillHereWindowMs,
    onCaptureFault: () => restartCapture?.(),
    // The meeting then ends `left_alone`; this fault tells that leave apart from a room that emptied.
    onCaptureFaultLeave: (i) => sttFaults.record(captureFaultLeaveFault(i)),
  });
  console.log(`[bot] aloneness: silence adapter + deaf-capture guard enabled (window_ms=${aloneSilenceWindowMs},`
    + ` never_heard_window_ms=${neverHeardWindowMs ?? 'none'}, people_still_here_window_ms=${peopleStillHereWindowMs ?? 'none'})`);

  const deafLane = createDeafLaneMonitor({
    activity,
    onDeaf: (i) => sttFaults.record(deafLaneFault(i, engine?.coverageLine?.())),
  });
  // A meeting that is not transcribed has no lane to go deaf.
  const transcribing = inv.transcribeEnabled !== false && !!inv.transcriptionServiceUrl;
  const stopDeafLane = transcribing ? deafLane.start() : () => { /* nothing to guard */ };

  return {
    activity, aloneness, aloneSilenceWindowMs, deafLane, sttFaults, retainedContext,
    setEngine(e) { engine = e; },
    setCaptureRepair(restart) { restartCapture = restart; },
    setSecondEntry(read) { secondEntry = read; },
    recordGap(range) { if (sourceGaps.length < MAX_SOURCE_GAPS) sourceGaps.push(range); },
    degraded(recording) {
      const ranges = [...(engine?.missingRanges?.() ?? []), ...sourceGaps];
      const line = describeGaps(ranges);
      if (line) console.error(line);
      const again = secondEntry();
      return mergeDegraded(recording?.report(), sttFaults.report(), transcriptGapsReport(ranges),
        audioLevelsReport(engine?.audioLevels?.()), again ? { second_entry: again } : undefined);
    },
    stop() { stopRoomLine(); stopDeafLane(); },
  };
}
