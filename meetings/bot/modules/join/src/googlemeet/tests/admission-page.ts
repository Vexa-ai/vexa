/** A stand-in Meet page for the admission tests, and the checks they count. No browser, no live meeting. */
import { AdmissionError } from "../../shared/admission";
import {
  googleNoticeDialogSelector, googleRecordingNoticeLabelSelector, googleRecordingNoticeText,
} from "../selectors";

/**
 * Minimal Playwright-Page stand-in. `visible` = the selectors that resolve
 * isVisible()===true on this page; `captcha` = the reCAPTCHA shape on the page;
 * `participantLabels` = aria-labels returned for [data-participant-id] tiles
 * (drives countRealParticipantTiles). Matches exactly the surface the admission
 * detectors use.
 *
 *   false        — no reCAPTCHA anywhere.
 *   'invisible'  — reCAPTCHA Enterprise's background scoring frame: a
 *                  `/recaptcha/` FRAME exists, its iframe element is
 *                  display:none (isVisible false, no box). This is what sits on
 *                  a real Google Meet page — including the denial screen (#840).
 *   'live'       — an actual challenge: a visible, challenge-sized iframe
 *                  (bframe, 400x580) a human/agent can solve.
 */
type CaptchaMode = false | 'invisible' | 'live';
const RECAPTCHA_IFRAME = 'iframe[src*="recaptcha"]';

/** A dialog on the page: its whole text, and whether it offers "Join now". */
export type Dialog = { text: string; joinNow: boolean; label?: string; becomes?: string };
export const notice = (text: string): Dialog => ({ text, joinNow: true });

export function mockPage(visible: (string | Dialog)[], captcha: CaptchaMode = false, participantLabels: string[] = [], url = 'https://meet.google.com/abc-defg-hij', clicks: string[] = []): any {
  const captchaIframes: { visible: boolean; box: { x: number; y: number; width: number; height: number } | null }[] =
    captcha === 'live' ? [{ visible: true, box: { x: 300, y: 120, width: 400, height: 580 } }]
      : captcha === 'invisible' ? [{ visible: false, box: null }]
        : [];
  const iframeEl = (i: number) => ({
    isVisible: async () => !!captchaIframes[i]?.visible,
    boundingBox: async () => captchaIframes[i]?.box ?? null,
    getAttribute: async () => null,
  });
  const dialogs = () => visible.filter((v): v is Dialog => typeof v !== 'string');
  // A notice's dialogs, narrowed by text as Playwright's filter() does; a click names the dialog it hit.
  const notices = (keep: (d: Dialog) => boolean): any => ({
    filter: ({ hasText, hasNotText }: { hasText?: RegExp; hasNotText?: RegExp }) =>
      notices((d) => keep(d) && (!hasText || hasText.test(d.text)) && !(hasNotText && hasNotText.test(d.text))),
    locator: () => ({
      first: () => ({
        isVisible: async () => dialogs().some((d) => d.joinNow && keep(d)),
        click: async (opts?: { trial?: boolean }) => {
          const hit = dialogs().find((d) => d.joinNow && keep(d));
          if (!hit) throw new Error('no such dialog');
          if (opts?.trial) { if (hit.becomes) hit.text = hit.becomes; return; }
          clicks.push(hit.text);
          visible.splice(visible.indexOf(hit), 1);
        },
      }),
    }),
  });
  const inDialog = (sel: string) => {
    const m = /^\[role="dialog"\]:has-text\("(.+)"\)$/.exec(sel);
    return !!m && dialogs().some((d) => d.text.toLowerCase().includes(m[1].toLowerCase()));
  };
  return {
    locator: (sel: string) => sel === googleNoticeDialogSelector ? notices(() => true)
      : sel === googleRecordingNoticeLabelSelector ? notices((d) => googleRecordingNoticeText.test(d.label ?? '')) : sel === RECAPTCHA_IFRAME
      ? {
        first: () => iframeEl(0),
        nth: (i: number) => iframeEl(i),
        count: async () => captchaIframes.length,
        evaluateAll: async () => [],
      }
      : {
        first: () => ({
          isVisible: async () => visible.includes(sel) || inDialog(sel),
          getAttribute: async () => null,
          click: async () => { clicks.push(sel); },
        }),
        count: async () => (visible.includes(sel) ? 1 : 0),
        evaluateAll: async () => participantLabels,
      },
    mouse: { move: async () => {} },
    url: () => url,
    screenshot: async () => {},
    waitForTimeout: async (_ms: number) => {},
    frames: () => (captcha
      ? [{ url: () => 'https://meet.google.com/' }, { url: () => 'https://www.google.com/recaptcha/enterprise/anchor?ar=1' }]
      : [{ url: () => 'https://meet.google.com/' }]),
  };
}

let passed = 0, failed = 0;
export async function check(name: string, actual: boolean, expected: boolean, detail?: string) {
  if (actual === expected) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name} (expected ${expected}, got ${detail ?? actual})`); failed++; }
}

/**
 * Outcome of a shipped admission wait, with a WATCHDOG: if no verdict lands within
 * `watchdogMs` the wait is still polling — which is exactly the #840 failure mode
 * (`awaiting_admission` forever), so it must read as a distinct, failing outcome.
 */
export async function outcomeOf(run: Promise<unknown>, watchdogMs = 10_000): Promise<string> {
  const watchdog = new Promise<string>(resolve => {
    const t = setTimeout(() => resolve('NO-VERDICT (still polling after watchdog)'), watchdogMs);
    (t as any).unref?.();
  });
  return Promise.race([
    run.then(
      () => 'resolved',
      (e: any) => (e instanceof AdmissionError ? `AdmissionError:${e.outcome}` : `Error:${e.message}`),
    ),
    watchdog,
  ]);
}

/** Print the count and end the process with it. */
export function finish(): never {
  console.log(`\n=== summary: ${passed} passed, ${failed} failed ===`);
  process.exit(failed > 0 ? 1 : 0);
}
