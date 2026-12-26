/**
 * The bot's entry point: read the invocation, wire every port to its real implementation, run one meeting to its end,
 * clean up, and exit with the meeting's exit code.
 *
 * This file and wiring/ are the only places that know both the orchestrator and the real implementations. Nothing here
 * decides anything about a meeting.
 */
// FIRST, before any lane: it puts this launch's hot settings where the lanes read them as they load.
import { hotLaunch } from './hot/env.js';
import { InvocationError, loadInvocation, speakerLaneConfig, type Invocation } from './config/index.js';
import { createOrchestrator, processDeadline } from './orchestrator/index.js';
import { installSignalHandlers } from './orchestrator/signals.js';
import { buildJoinEvidence } from './join/evidence.js';
import { uploadJoinFailureScreenshot } from './join/screenshot.js';
import { runBrowserSession } from './session/browser-session.js';
import { consoleLifecycleSink, wireControlPlane } from './wiring/control-plane.js';
import { wireLanguage } from './wiring/language.js';
import type { MeetingBackendFactory } from './sources/port.js';
import { wireMeetingHealth } from './wiring/meeting-health.js';
import { wireSession } from './wiring/session-kind.js';
import { closeEverything } from './wiring/teardown.js';
import { startLogRing, wireTelemetry } from './wiring/telemetry.js';

export interface MainOptions {
  /** Supplied only by a worker entry that brings its own meeting backend (wiring/meeting-backend.ts). */
  backend?: MeetingBackendFactory;
}

export async function main(env: NodeJS.ProcessEnv = process.env, options: MainOptions = {}): Promise<number> {
  // A bot-account sign-in or check is not a meeting.
  if (env.VEXA_BROWSER_SESSION) return runBrowserSession(env);

  const inv = loadInvocationOrReport(env);
  if (!inv) return 1;

  const logRing = startLogRing(inv, env);
  const plane = wireControlPlane(inv, hotLaunch);

  // A termination signal ends the active phase gracefully, bounded by the watchdog in orchestrator/signals.ts. It is
  // listened for from before the browser starts: a stop that comes while it does is kept, and ends the run at once.
  let stopAsked: number | undefined;
  let stopRun = (_reason: 'stopped', endBy: number): void => { stopAsked = endBy; };
  const releaseSignals = installSignalHandlers({ stop: (reason, endBy) => stopRun(reason, endBy) });

  const telemetry = wireTelemetry(inv, env, plane.transcript, logRing);
  const laneConfig = speakerLaneConfig(inv.platform, env, hotLaunch.envByLanguage);
  const health = wireMeetingHealth(inv, env);
  plane.hot.watchAudio(() => health.activity.snapshot().firstRemoteAudioAt);
  if (laneConfig) console.log(`[bot] speaker-stream tuning enabled: ${JSON.stringify(laneConfig)}`);
  const language = wireLanguage(inv, telemetry);
  const session = await wireSession(inv, env, { plane, telemetry, health, language, laneConfig, hotLaunch }, options.backend);
  const { join, recording } = session;

  const orchestrator = createOrchestrator(inv, {
    lifecycle: plane.lifecycle,
    join,
    evidence: buildJoinEvidence,
    pipeline: session.pipeline,
    acts: session.acts,
    aloneness: session.aloneness,
    recording,
    reachability: plane.reachability,
    // The node this bot runs on, and the one picture of a failed join: the retry can go elsewhere, and a person can
    // see what the bot saw.
    nodeName: process.env.VEXA_NODE_NAME || undefined,
    failureScreenshot: () => uploadJoinFailureScreenshot({
      inv,
      capture: join.screenshot ? () => join.screenshot!() : undefined,
    }),
    logTail: () => telemetry.logTail(),
    degraded: () => health.degraded(recording),
    retainedContext: () => health.retainedContext?.report(),
  });
  session.onReady?.(orchestrator);
  stopRun = (_reason, endBy) => orchestrator.stopBy(endBy);
  if (stopAsked !== undefined) orchestrator.stopBy(stopAsked);

  try {
    const { maxActiveMs } = session;
    const result = await orchestrator.run({ maxActiveMs, onActive: processDeadline(maxActiveMs) });
    session.logStats?.(result);
    return result.exitCode;
  } finally {
    await closeEverything({ plane, telemetry, health, session });
    // Last: a signal that arrives while the tape uploads or the browser closes must not end the process.
    releaseSignals();
  }
}

/** The invocation, or undefined after reporting `failed` with `validation_error`. There is no checked callback URL
 *  yet, so that report goes to the console. */
function loadInvocationOrReport(env: NodeJS.ProcessEnv): Invocation | undefined {
  try {
    return loadInvocation(env);
  } catch (e) {
    if (!(e instanceof InvocationError)) throw e;
    console.error(`[bot] FATAL ${e.message}`);
    consoleLifecycleSink().emit({
      connection_id: env.VEXA_CONNECTION_ID ?? '', status: 'failed', failure_stage: 'requested',
      completion_reason: 'validation_error', reason: e.message, exit_code: 1,
    }).catch(() => {});
    return undefined;
  }
}

if (import.meta.url === `file://${process.argv[1]}`) {
  main().then((code) => process.exit(code)).catch((e) => { console.error(e); process.exit(1); });
}
