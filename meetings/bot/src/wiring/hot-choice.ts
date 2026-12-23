/**
 * Which join module and capture script a launch runs: the signed ones its hot configuration names, verified, or the
 * image's own with the reason. A launch that names a bundle first asks meeting-api what to run now; only the bundles
 * of its answer run. What ran is written on the launch's report. None of it throws.
 */
import type { Invocation } from '../config/index.js';
import type { HotLaunch } from '../hot/env.js';
import { confirmHotLaunch, type ConfirmedLaunch } from '../hot/confirm.js';
import { loadJoinModule, type JoinModule } from '../join/loader.js';
import { loadCaptureScript, type CaptureScript } from '../capture/index.js';
import type { HotRan } from './hot-stamp.js';

export interface HotChoice {
  joinModule: Promise<JoinModule>;
  joinPolicy: Promise<ConfirmedLaunch['joinPolicy']>;
  captureScript: Promise<CaptureScript>;
}

/** Asked while the browser starts, so that it costs the join no time. */
export function chooseWhatToRun(inv: Invocation, hotLaunch: HotLaunch, ran: HotRan): HotChoice {
  const named = !!(hotLaunch.join || hotLaunch.capture);
  const confirming: Promise<ConfirmedLaunch> = named
    ? confirmHotLaunch(hotLaunch, { callbackUrl: inv.meetingApiCallbackUrl, token: inv.token, connectionId: inv.connectionId })
    : Promise.resolve({ status: 'same', joinPolicy: hotLaunch.joinPolicy });
  void confirming.then((c) => {
    if (!named) return;
    ran.confirm = c.status;
    console.log(`[bot-hot] confirm: ${c.status}${c.detail ? ` (${c.detail})` : ''}`);
    if (c.problems?.length) {
      ran.problems = [...ran.problems, ...c.problems];
      console.log(`[bot-hot] confirm: kept the image's join value for: ${c.problems.join('; ')}`);
    }
  });
  const joining = confirming.then((c) => loadJoinModule(c.join));
  const capturing = confirming.then((c) => loadCaptureScript(c.capture));
  void joining.then((r) => { ran.join = r.report; });
  void capturing.then((r) => { ran.capture = r.report; });
  return {
    joinModule: joining.then((r) => r.join),
    joinPolicy: confirming.then((c) => c.joinPolicy),
    captureScript: capturing.then((r) => r.script),
  };
}
