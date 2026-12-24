/**
 * The aloneness monitor: asks every rule on a timer and tells the orchestrator, once, that the bot is alone.
 */
import type { AlonenessSource } from '../ports.js';
import type { RemoteAudioActivitySource } from './activity-tap.js';
import { silenceAlonenessAdapter, speakingSourceAdapter, type AlonenessAdapter } from './verdict.js';
import { createNeverHeardAdapter } from './never-heard.js';
import { createPeopleStillHereAdapter } from './people-still-here.js';
import { deafCaptureGuardAdapter } from './deaf-capture-guard.js';
import { rosterEmptyForMs } from './roster.js';
import { CAPTURE_FAULT_LOG_INTERVAL_MS, DEFAULT_ALONENESS_POLL_MS, type TimerScheduler } from './polling.js';

/** A capture-fault that outlived its repair attempt and one further window, ending the meeting. */
export interface CaptureFaultIncident {
  /** How long the capture-fault verdict has held. */
  deafForMs: number;
  /** Remote streams the page last reported as connected. */
  streamsConnected?: number;
  framesDelivered: number;
}

/** The typed fault a capture-fault leave is recorded as, on the same accumulator (and so the same
 *  terminal lifecycle `stt_fault` and `reason`) every other degradation reaches. The completion
 *  reason stays `left_alone`; this is what tells that leave apart from an emptied room. */
export function captureFaultLeaveFault(i: CaptureFaultIncident): { source: 'capture'; kind: 'capture_fault'; detail: string } {
  return {
    source: 'capture', kind: 'capture_fault',
    detail: `no remote frames from ${i.streamsConnected ?? 'unknown'} connected stream(s) for`
      + ` ${Math.round(i.deafForMs / 1000)}s after the capture repair attempt (frames_delivered=${i.framesDelivered})`,
  };
}

export function createSilenceAlonenessSource(options: {
  activity: RemoteAudioActivitySource;
  windowMs: number;
  /** How long to wait while nobody was heard yet; without it the silence window decides that too. */
  neverHeardWindowMs?: number;
  /** How long silence may last while the page names somebody besides the bot; without it that rule is off. */
  peopleStillHereWindowMs?: number;
  adapters?: readonly AlonenessAdapter[];
  now?: () => number;
  pollMs?: number;
  setInterval?: TimerScheduler['setInterval'];
  clearInterval?: TimerScheduler['clearInterval'];
  log?: (message: string) => void;
  /** Called AT MOST ONCE per subscription, the first time a capture-fault is suspected (#1192):
   *  the one cheap repair attempt (restart the page-side capture). Optional — with no hook the
   *  guard holds for the same window and then leaves. */
  onCaptureFault?: () => void;
  /** Called once, just before the aloneness callback, when a capture-fault ends the meeting: the
   *  fault outlived the repair attempt by a full window. Lets the caller record why the bot left. */
  onCaptureFaultLeave?: (incident: CaptureFaultIncident) => void;
}): AlonenessSource {
  const now = options.now ?? Date.now;
  const pollMs = options.pollMs ?? DEFAULT_ALONENESS_POLL_MS;
  const adapters = options.adapters ?? [
    options.neverHeardWindowMs === undefined ? silenceAlonenessAdapter : createNeverHeardAdapter(options.neverHeardWindowMs),
    deafCaptureGuardAdapter, speakingSourceAdapter,
    ...(options.peopleStillHereWindowMs === undefined ? [] : [createPeopleStillHereAdapter(options.peopleStillHereWindowMs)]),
  ];
  const setIntervalFn = options.setInterval ?? ((callback, ms) => setInterval(callback, ms));
  const clearIntervalFn = options.clearInterval ?? ((handle) => clearInterval(handle as ReturnType<typeof setInterval>));
  const log = options.log ?? ((message) => console.log(`[bot] ${message}`));

  return {
    onAlone(callback): () => void {
      let handle: unknown;
      let stopped = false;
      let fired = false;
      /** Capture-fault incident state (#1192): when it started, when it last said so, and whether
       *  the single repair attempt has been spent. */
      let captureFaultSince: number | null = null;
      let captureFaultLoggedAt: number | null = null;
      let captureFaultRepairAttempted = false;

      const stop = (): void => {
        if (stopped) return;
        stopped = true;
        if (handle !== undefined) clearIntervalFn(handle);
      };
      const tick = (): void => {
        if (stopped || fired || adapters.length === 0) return;
        const at = now();
        const snapshot = options.activity.snapshot();
        let captureFault = false;
        let held = false;
        for (const adapter of adapters) {
          const verdict = adapter.evaluate(snapshot, at, options.windowMs);
          // A deaf capture is not an immediate leave and not a veto: it withholds the verdict for
          // a bounded time and reports.
          if (verdict === 'capture-fault') { captureFault = true; continue; }
          if (verdict !== 'alone') { held = true; break; }
        }
        // The incident ends only when the capture delivers a frame again. A capture restart
        // re-latches ready, which makes the silence adapter object for one window without any
        // frame arriving; that objection holds the leave but does not restart the incident clock.
        const delivered = captureFaultSince !== null
          && snapshot.lastRemoteFrameAt !== undefined && snapshot.lastRemoteFrameAt >= captureFaultSince;
        if (delivered || (!held && !captureFault)) {
          captureFaultSince = null;
          captureFaultLoggedAt = null;
        }
        // A room still held by a speaking source can have a dead capture: that is reported and repaired
        // like any other, only the leave waits until the sources stop too.
        if (held && !captureFault) return;
        if (captureFault) {
          // Streams are connected and delivering nothing — the bot is deaf, not alone (#1192).
          // Hold the meeting open, attempt one capture restart, and keep checking. A fault that
          // persists one full window after that attempt ends the meeting: a capture that is still
          // silent by then is not coming back, and holding longer only runs the bot to the
          // orchestrator's maxActiveMs ceiling with nothing captured.
          if (captureFaultSince === null) captureFaultSince = at;
          const deafForMs = at - captureFaultSince;
          if (!held && deafForMs >= options.windowMs) {
            captureFaultSince = null;
            captureFaultLoggedAt = null;
            fired = true;
            stop();
            log(`aloneness: capture-fault persisted after the repair attempt — leaving`
              + ` (streams=${snapshot.streamsConnected}, frames_delivered=${snapshot.framesDelivered ?? 0},`
              + ` last_frame_at=${snapshot.lastRemoteFrameAt ?? 'never'}, window_ms=${options.windowMs},`
              + ` deaf_for_ms=${deafForMs})`);
            try {
              options.onCaptureFaultLeave?.({
                deafForMs,
                streamsConnected: snapshot.streamsConnected,
                framesDelivered: snapshot.framesDelivered ?? 0,
              });
            } catch { /* recording the reason must never block the leave */ }
            callback();
            return;
          }
          if (captureFaultLoggedAt === null || at - captureFaultLoggedAt >= CAPTURE_FAULT_LOG_INTERVAL_MS) {
            captureFaultLoggedAt = at;
            log(`aloneness: capture-fault suspected (streams=${snapshot.streamsConnected}, no frames for window)`
              + ` — holding left_alone (frames_delivered=${snapshot.framesDelivered ?? 0},`
              + ` last_frame_at=${snapshot.lastRemoteFrameAt ?? 'never'}, window_ms=${options.windowMs},`
              + ` deaf_for_ms=${deafForMs})`);
          }
          if (!captureFaultRepairAttempted && options.onCaptureFault) {
            captureFaultRepairAttempted = true;
            log('aloneness: capture-fault — attempting one capture restart');
            try { options.onCaptureFault(); } catch { /* a repair attempt must never break the monitor */ }
          }
          return;
        }
        fired = true;
        stop();
        log(`aloneness: silence verdict (first_ready_at=${snapshot.firstReadyAt},`
          + ` first_remote_audio_at=${snapshot.firstRemoteAudioAt ?? 'never'}, last_remote_audio_at=${snapshot.lastRemoteAudioAt},`
          + ` window_ms=${options.windowMs}, never_heard_window_ms=${options.neverHeardWindowMs ?? 'none'},`
          + ` people_still_here_window_ms=${options.peopleStillHereWindowMs ?? 'none'},`
          + ` roster_empty_for_ms=${rosterEmptyForMs(snapshot, at) ?? 'unknown'})`);
        callback();
      };

      handle = setIntervalFn(tick, pollMs);
      tick();
      return stop;
    },
  };
}
