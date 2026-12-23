/**
 * Closing everything after the meeting, in an order that matters. Every step is best-effort: a cleanup failure never
 * changes the exit code the meeting already produced.
 */
import type { ControlPlane } from './control-plane.js';
import type { Telemetry } from './telemetry.js';
import type { MeetingHealth } from './meeting-health.js';
import type { WiredSession } from './session.js';

export async function closeEverything({ plane, telemetry, health, session }: {
  plane: ControlPlane;
  telemetry: Telemetry;
  health: MeetingHealth;
  session: WiredSession;
}): Promise<void> {
  // The terminal report is sent: a refused redis login from here on is the removed user, and ends the client.
  plane.redisSession.end();
  health.stop();
  // The orchestrator already stopped the pipeline on a normal end; a second stop does nothing. (#593)
  await session.pipeline.stop().catch(() => { /* best-effort */ });
  await telemetry.close();
  await session.close?.();
  await plane.close();
}
