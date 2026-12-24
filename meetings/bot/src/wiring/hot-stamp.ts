/**
 * Puts what this launch actually ran on every lifecycle event as `bot_hot` (bot-hot.v1 Report): settings, bundles,
 * fallbacks and problems, so that a variant is judged by the code and values that ran. meeting-api keeps it with the
 * meeting.
 *
 * Without a hot configuration nothing is added. With one and a control plane, the bot's own `active` event is sent
 * once more, as it was, when audio first flows (hot/report.ts), and every report says so (`audio_signal`).
 */
import type { LifecycleEvent } from '../config/index.js';
import type { LifecycleSink } from '../orchestrator/ports.js';
import type { HotLaunch } from '../hot/env.js';
import type { HotValues } from '../hot/types.js';
import type { ConfirmStatus } from '../hot/confirm.js';
import type { BundleReport } from '../hot/signed-bundle.js';
import { audioReport, watchFirstAudio } from '../hot/report.js';

/** The report, filled in as the launch learns what it ran. */
export interface HotRan {
  settings: HotValues;
  settings_by_language: Record<string, HotValues>;
  problems: string[];
  join?: BundleReport;
  capture?: BundleReport;
  confirm?: ConfirmStatus;
  audio_signal?: true;
}

export interface HotStamp {
  /** The sink that stamps every event. */
  sink: LifecycleSink;
  ran: HotRan;
  /** Start watching for the first audio, read from the capture's record once it exists. */
  watchAudio(firstAudioAt: () => number | undefined): void;
}

export function stampHotReport(
  sink: LifecycleSink,
  hotLaunch: HotLaunch,
  opts: { underControlPlane: boolean },
): HotStamp {
  const audioSignal = hotLaunch.received && opts.underControlPlane;
  const ran: HotRan = {
    settings: hotLaunch.settings, settings_by_language: hotLaunch.settingsByLanguage, problems: hotLaunch.problems,
    ...(audioSignal ? { audio_signal: true as const } : {}),
  };
  let joinedAt: number | undefined;
  let firstAudio: () => number | undefined = () => undefined;
  let activeEvent: LifecycleEvent | undefined;
  let stopWatch: () => void = () => { /* not started */ };

  const stamp = (e: LifecycleEvent): LifecycleEvent => {
    if (!hotLaunch.received) return e;
    if (e.status === 'active') { joinedAt ??= Date.now(); activeEvent ??= e; }
    else if (joinedAt !== undefined) stopWatch();     // past `active`: a repeated one would come too late
    return { ...e, bot_hot: { ...ran, ...audioReport(joinedAt, firstAudio(), Date.now()) } } as LifecycleEvent;
  };
  const stamped: LifecycleSink = {
    ...sink,
    emit: (e) => sink.emit(stamp(e)),
    ...(sink.emitReachable ? { emitReachable: (e: LifecycleEvent) => sink.emitReachable!(stamp(e)) } : {}),
  };

  return {
    sink: stamped,
    ran,
    watchAudio(firstAudioAt) {
      firstAudio = firstAudioAt;
      if (!audioSignal) return;
      stopWatch = watchFirstAudio({
        joined: () => activeEvent !== undefined,
        firstAudioAt,
        send: () => { if (activeEvent) void stamped.emit(activeEvent).catch(() => { /* best-effort */ }); },
      });
    },
  };
}
