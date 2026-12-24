/**
 * JoinDriver adapter (2b) — wraps @vexa/join (the platform join/admission/removal/leave brick)
 * behind the orchestrator's JoinDriver port. ALL platform/DOM knowledge stays in the brick; this
 * only maps @vexa/join's JoinState → lifecycle.v1 BotStatus and routes the per-platform leave/
 * removal. The orchestrator never imports @vexa/join — only this adapter does. (Ported from
 * services/vexa-bot_new/src/adapters/join-vexa.ts onto the v0.12 ports/contracts.)
 */
import type { Page } from '@vexa/remote-browser';
import * as bakedJoin from '@vexa/join';
import type { JoinState, Platform as JoinPlatform, AdmissionOutcome } from '@vexa/join';
import type { JoinModule } from './join-loader.js';
import { joinModuleFor, legacyJoinPolicyFromEnv, withHotPolicy } from './join-loader.js';
import type { BotStatus } from './contracts.js';
import type { Invocation } from './config.js';
import type { JoinDriver, JoinOutcome, JoinResult, JoinSignals } from './ports.js';

/**
 * Map @vexa/join's typed AdmissionError `outcome` → a JoinOutcome (G1).
 *
 * The admission wait THROWS an `AdmissionError` carrying a precise `outcome`; without this the
 * orchestrator's catch blanket-maps every throw to a transient `join_failure`, a reason that may be
 * tried again (`bots/lifecycle/occurrence.py`), and another bot goes to a call whose host actually
 * DENIED the first, burning quota. Mapping the outcome
 * keeps the truth: a `denial` → `rejected` → `awaiting_admission_rejected` (PERMANENT, no retry); a
 * `lobby_timeout` → `timeout` → `awaiting_admission_timeout` (transient, a legit retry); a `join_failure`
 * stays `error` → `join_failure` (transient); an `auth_session_missing` (signed-out profile in
 * authenticated mode) → `auth_missing` → `auth_session_missing` (PERMANENT — a re-spawn against a dead
 * profile can never succeed). NB: a distinct `blocked` reason needs a sealed-contract
 * `CompletionReason` value (contract change) — until then a detected block surfaces via this same path.
 */
export function admissionOutcomeToJoinOutcome(outcome: AdmissionOutcome): JoinOutcome {
  switch (outcome) {
    case 'denial':               return 'rejected';
    case 'lobby_timeout':        return 'timeout';
    case 'auth_session_missing': return 'auth_missing';
    case 'meeting_not_found':    return 'not_found';
    case 'join_failure':         return 'error';
    default:                     return 'error';
  }
}

/**
 * Whether the bot turns participants' video off once it is in the call. The bot needs the call's
 * audio and the active-speaker tile, never the pictures, and on Zoom web every camera that is on
 * costs a software video decode taken from the same CPU limit as the audio capture. Zoom only,
 * where the web client offers "Stop Incoming Video"; `videoReceiveEnabled: true` keeps video on.
 */
export function wantsIncomingVideoOff(inv: Pick<Invocation, 'platform' | 'videoReceiveEnabled'>): boolean {
  return inv.platform === 'zoom' && inv.videoReceiveEnabled !== true;
}

/** @vexa/join JoinState → lifecycle.v1 BotStatus (null = not a bot-status transition). */
function mapState(s: JoinState): BotStatus | null {
  switch (s) {
    case 'awaiting_admission': return 'awaiting_admission';
    case 'admitted':           return 'active';
    case 'blocked':
    case 'needs_human_help':   return 'needs_help';
    default:                   return null;   // 'joining'/'leaving' — orchestrator owns those
  }
}

/** The reason the join layer attached to a state (its `needs_human_help` / `blocked` detail), if any. */
export function joinStateReason(detail: unknown): string | undefined {
  if (!detail || typeof detail !== 'object') return undefined;
  const r = (detail as { reason?: unknown }).reason;
  return typeof r === 'string' && r.trim() ? r.trim() : undefined;
}

/** Map the bot's platform string to @vexa/join's Platform. */
export function joinPlatform(p: string): JoinPlatform {
  return (p === 'teams' || p === 'zoom' || p === 'jitsi' || p === 'nextcloud_talk' || p === 'telemost') ? p : 'google_meet';
}

/**
 * The join attempt's stopwatch (#1059, #1058).
 *
 * Production could see THAT a bot died on its way in and, from the row alone, nothing else — so a
 * Teams refusal at ~20s and a Meet lobby expiry at ~13min were one undifferentiated label. The
 * discriminator was never exotic: it is the clock. This starts when the join does, marks the moment
 * the waiting room first appears, and reports the three intervals a classifier needs.
 *
 * Wall-clock (`Date.now`) by design, injectable for tests. A container-lifetime measurement does not
 * need a monotonic source, and the interval is compared against a budget that is itself wall-clock.
 */
export function createJoinTimer(now: () => number = Date.now) {
  const startedAt = now();
  let lobbyAt: number | undefined;
  return {
    /** Mark the FIRST lobby observation. Idempotent — the platform may report it repeatedly. */
    markLobby(): void {
      if (lobbyAt === undefined) lobbyAt = now();
    },
    /** The signals as of this instant, merged with whatever the caller already knows. */
    signals(extra: JoinSignals = {}): JoinSignals {
      const at = now();
      const out: JoinSignals = {
        totalMs: at - startedAt,
        reachedLobby: lobbyAt !== undefined,
        ...extra,
      };
      if (lobbyAt !== undefined) {
        out.timeToLobbyMs = lobbyAt - startedAt;
        out.timeInLobbyMs = at - lobbyAt;
      }
      return out;
    },
  };
}

/** The operator's choice, for every bot, to accept Google Meet's notice that it records or transcribes the
 *  call (VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE, forwarded by the runtime). Off unless 1 or true. */
export function acceptsRecordingNotice(env: NodeJS.ProcessEnv = process.env): boolean {
  return ['1', 'true'].includes((env.VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE || '').trim().toLowerCase());
}

export function createBrowserJoinDriver(
  page: Page, inv: Invocation, now: () => number = Date.now,
  /** the join module this launch runs: a verified bundle (join-loader.ts) or the baked one */
  join: JoinModule = bakedJoin,
  /** the launch's join_policy (bot-hot.v1 joinPolicy), when meeting-api sent one */
  hotPolicy?: Record<string, Record<string, unknown>>,
): JoinDriver {
  const {
    joinMeeting, AdmissionError,
    leaveGoogleMeet, leaveMicrosoftTeams, leaveZoomMeeting, leaveJitsiMeeting, leaveNextcloudTalkMeeting, leaveTelemostMeeting,
    startGoogleRemovalMonitor, startTeamsRemovalMonitor, startZoomRemovalMonitor, startJitsiRemovalMonitor,
    startNextcloudTalkRemovalMonitor, startTelemostRemovalMonitor,
    stopZoomIncomingVideo,
  } = joinModuleFor(inv.platform, join);
  // The launch's join_policy: meeting-api's choice, field by field, over the deployment's knock env.
  const joinPolicy = withHotPolicy(legacyJoinPolicyFromEnv(), hotPolicy);
  const platform = joinPlatform(inv.platform);
  // The deadline the CONTROL PLANE issued for this run. A lobby wait is only an "expiry" relative
  // to the budget we ourselves handed the bot (#862) — without it, the classifier can say the bot
  // waited 13 minutes but not whether that was the whole allowance or a third of it.
  const lobbyBudgetMs = inv.automaticLeave?.waitingRoomTimeout;
  // The signals as of the last join attempt's exit. This is the ONLY channel for a
  // non-`AdmissionError` throw (a browser crash, a navigation error): that stack unwinds past every
  // return path, so the measurements have to be parked somewhere the orchestrator's catch can still
  // reach them. Closure state, not a field — the port stays a plain interface.
  let lastSignals: JoinSignals | undefined;
  return {
    async join(report): Promise<JoinResult> {
      const timer = createJoinTimer(now);
      const signals = (extra: JoinSignals = {}): JoinSignals => {
        const s = timer.signals({ ...(lobbyBudgetMs ? { lobbyBudgetMs } : {}), ...extra });
        lastSignals = s;
        return s;
      };
      let r;
      try {
        r = await joinMeeting(page, {
          meetingUrl: inv.meetingUrl ?? '',
          platform,
          botName: inv.botName,
          passcode: inv.passcode,                      // zoom passcode screen / jitsi room password
          jitsiHosts: inv.meetingHostAllow,            // where an embedded jitsi room may be served from
          authenticated: inv.authenticated,            // join as a signed-in user (persistent context)
          waitingRoomTimeoutMs: inv.automaticLeave?.waitingRoomTimeout,
          joinPolicy: joinPolicy as any,
          acceptRecordingNotice: acceptsRecordingNotice(),
          hooks: {
            onState: (s: JoinState, detail?: unknown) => {
              // Stamp the lobby arrival BEFORE reporting: `report` is fire-and-forget and may be
              // serialized behind an in-flight HTTP callback, so timing it would measure our own
              // callback latency rather than the platform's. Best-effort — a stopwatch fault must
              // never interfere with the state report it accompanies.
              try { if (s === 'awaiting_admission') timer.markLobby(); } catch { /* fail-open */ }
              const bs = mapState(s);
              if (!bs) return;
              // An escalation carries WHY (`consent_required`, `unknown_blocking_state`, …): the
              // control plane keeps it on the `needs_help` hop, the only durable place it can live.
              const reason = bs === 'needs_help' ? joinStateReason(detail) : undefined;
              void report(bs, reason ? { reason } : undefined);
            },
          },
        });
      } catch (e) {
        // A TYPED admission verdict (denial/lobby_timeout/join_failure) → map its outcome so the
        // control plane records the truth, not a generic retried `join_failure` (G1). CARRY the
        // AdmissionError's own message as the reason text (#926) — that's the real Zoom cause
        // ("auth_required: …", "host did not start …") the terminal lifecycle row would otherwise
        // lose, leaving meeting-api to synthesize "reason: None". A genuinely unexpected throw
        // (browser crash, navigation error) is NOT an AdmissionError → re-raise so the orchestrator
        // classifies it as a transient join_failure (and stamps `reason: String(e)` itself) — it
        // still gets the timings, because the orchestrator asks the driver for them on that path.
        if (e instanceof AdmissionError) {
          return {
            outcome: admissionOutcomeToJoinOutcome(e.outcome),
            reason: e.message,
            signals: signals({ detail: e.message, ...(e.platformResponse ? { platformResponse: e.platformResponse } : {}) }),
          };
        }
        signals({ detail: String(e) });   // park them for the orchestrator's catch, then re-raise
        throw e;
      }
      if (r.admitted) {
        await report('active');
        // Runs alongside the call: the menu control appears a few seconds after admission.
        if (wantsIncomingVideoOff(inv)) {
          void stopZoomIncomingVideo(page)
            .then((o) => console.log(`[bot] zoom incoming video: ${o}`))
            .catch(() => { /* never breaks the call */ });
        }
        return { outcome: 'admitted' };
      }
      const outcome: JoinOutcome = (r.state === 'blocked' || r.state === 'needs_human_help') ? 'blocked' : 'rejected';
      const detail = `join ended in state '${r.state}' without admission`;
      return { outcome, reason: detail, signals: signals({ detail }) };
    },
    lastSignals: () => lastSignals,
    async screenshot() {
      // The screen the join ended on (Meet's "You can't join this video call", the lobby, a 404).
      // Short bound: the terminal report waits for this, and a wedged page must not hold it.
      try {
        return await page.screenshot({ type: 'png', timeout: 2_000 });
      } catch {
        return undefined;
      }
    },
    onRemoval(cb) {
      if (platform === 'teams') return startTeamsRemovalMonitor(page, cb);
      if (platform === 'zoom')  return startZoomRemovalMonitor(page, cb);
      if (platform === 'jitsi') return startJitsiRemovalMonitor(page, cb);
      if (platform === 'nextcloud_talk') return startNextcloudTalkRemovalMonitor(page, cb);
      if (platform === 'telemost') return startTelemostRemovalMonitor(page, cb);
      return startGoogleRemovalMonitor(page, cb);
    },
    async leave(reason) {
      if (platform === 'teams') { await leaveMicrosoftTeams(page, undefined, reason); return; }
      if (platform === 'zoom')  { await leaveZoomMeeting(page, undefined, reason); return; }
      if (platform === 'jitsi') { await leaveJitsiMeeting(page, undefined, reason); return; }
      if (platform === 'nextcloud_talk') { await leaveNextcloudTalkMeeting(page, undefined, reason); return; }
      if (platform === 'telemost') { await leaveTelemostMeeting(page, undefined, reason); return; }
      await leaveGoogleMeet(page, undefined, reason);
    },
    async withdraw(reason) {
      // Bug 2 — cancel a PENDING join from the waiting room / pre-join screen. Two-step, both
      // best-effort:
      //  1. Click the platform's cancel/leave affordance. The stateless leave-click helpers already
      //     include the waiting-room selectors: Teams' teamsLeaveButtonMatchers carry the "Cancel" buttons
      //     "(for awaiting admission/waiting room)", and googleLeaveButtonMatchers include Cancel/Close. On
      //     Zoom the web client shows no reliable pre-admit cancel, so step 2 is the withdraw there.
      //  2. GUARANTEED DROP: close the page. Google Meet's lobby often exposes no clickable Cancel
      //     (just "Asking to join…"), so closing the tab is the reliable way to abandon the request;
      //     it is also the universal fallback if the cancel click missed. Closing the page after the
      //     click is harmless (the click already fired).
      try {
        if (platform === 'teams')      await leaveMicrosoftTeams(page, undefined, reason);
        else if (platform === 'zoom')  await leaveZoomMeeting(page, undefined, reason);
        else if (platform === 'jitsi') await leaveJitsiMeeting(page, undefined, reason);
        else if (platform === 'nextcloud_talk') await leaveNextcloudTalkMeeting(page, undefined, reason);
        else if (platform === 'telemost') await leaveTelemostMeeting(page, undefined, reason);
        else                           await leaveGoogleMeet(page, undefined, reason);
      } catch { /* best-effort: fall through to the guaranteed page close */ }
      try {
        if (!page.isClosed()) await page.close({ runBeforeUnload: false });
      } catch { /* best-effort */ }
    },
  };
}
