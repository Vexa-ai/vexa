/**
 * The navigation rule (navigation.ts) enforced in the bot's browser, and the join that fails when a
 * navigation was refused.
 *
 * Three layers, because each sees a different part of a navigation:
 *  1. request interception sees the first request of each navigation and every subresource, and aborts
 *     before anything leaves the browser;
 *  2. a CDP `Fetch` handler at the response stage sees each redirect hop's `Location` before Chromium
 *     follows it (Playwright does not route redirect hops), and fails the hop when the target is refused;
 *  3. a landing watcher blanks a top-level frame that ended off the list anyway. Its request has left
 *     by then; it is the fallback for a page with no CDP session.
 */
import type { BrowserContext, Page } from '@vexa/remote-browser';
import { resolveHost, type Resolver } from '@vexa/transcribe-whisper';
import {
  MEETING_HOST_REFUSED, checkNavigation, checkWithoutLookup, type NavigationPolicy, type Verdict,
} from './navigation.js';
import type { JoinDriver, JoinOutcome, JoinResult } from '../orchestrator/ports.js';

type Route = Parameters<Parameters<BrowserContext['route']>[1]>[0];
type Request = ReturnType<Route['request']>;
type CDPSession = Awaited<ReturnType<BrowserContext['newCDPSession']>>;

export interface NavigationGuard {
  /** The first refused top-level navigation, as a join failure reason; null while none. */
  refusal(): string | null;
}

export interface GuardOptions {
  resolver?: Resolver;
  log?: (line: string) => void;
}

function isTopLevel(request: Request): boolean {
  try { return request.frame().parentFrame() === null; } catch { return false; }
}

/** Hold every navigation of `context` (every page, popup and frame in it) to `policy`. */
export async function guardMeetingNavigation(context: BrowserContext, policy: NavigationPolicy,
  opts: GuardOptions = {}): Promise<NavigationGuard> {
  const resolver = opts.resolver ?? resolveHost;
  const log = opts.log ?? ((line: string) => console.warn(line));
  let refused: string | null = null;
  const refuse = (verdict: Exclude<Verdict, { ok: true }>, topLevel: boolean, how: string) => {
    const line = `navigation failed — ${how} to ${verdict.host} refused: ${verdict.why}`;
    log(`[bot] ${MEETING_HOST_REFUSED}: ${line}`);
    if (topLevel && !refused) refused = `${MEETING_HOST_REFUSED}: ${line}`;
  };

  // 1. The first request of every navigation, and every subresource.
  await context.route(() => true, async (route: Route) => {
    const request = route.request();
    let url: URL;
    try { url = new URL(request.url()); } catch { return route.fallback(); }
    const navigation = request.isNavigationRequest();
    const topLevel = navigation && isTopLevel(request);
    const verdict = navigation
      ? await checkNavigation(url, policy, topLevel, resolver)
      : checkWithoutLookup(url, policy, false);
    if (verdict.ok) {
      if (topLevel) log(`[bot] navigation guard: allowed a navigation to ${url.hostname}`);
      return route.fallback();
    }
    refuse(verdict, topLevel, navigation ? 'a navigation' : 'a request');
    return route.abort('blockedbyclient');
  });

  // 2. Every redirect hop of a document, before the browser follows it.
  const watchRedirects = async (page: Page) => {
    let cdp: CDPSession;
    try {
      cdp = await context.newCDPSession(page);
      const tree = await cdp.send('Page.getFrameTree') as { frameTree: { frame: { id: string } } };
      const mainFrameId = tree.frameTree.frame.id;
      cdp.on('Fetch.requestPaused', (ev: {
        requestId: string; frameId?: string; request: { url: string };
        responseStatusCode?: number; responseHeaders?: Array<{ name: string; value: string }>;
      }) => {
        void (async () => {
          const status = ev.responseStatusCode ?? 0;
          const location = (ev.responseHeaders ?? []).find((h) => h.name.toLowerCase() === 'location')?.value;
          if (status >= 300 && status < 400 && location) {
            let target: URL | null = null;
            try { target = new URL(location, ev.request.url); } catch { target = null; }
            const topLevel = ev.frameId === mainFrameId;
            const verdict: Verdict = target ? await checkNavigation(target, policy, topLevel, resolver) : { ok: true };
            if (!verdict.ok) {
              refuse(verdict, topLevel, 'a redirect');
              await cdp.send('Fetch.failRequest', { requestId: ev.requestId, errorReason: 'BlockedByClient' });
              return;
            }
            if (topLevel && target) log(`[bot] navigation guard: allowed a redirect to ${target.hostname}`);
          }
          await cdp.send('Fetch.continueRequest', { requestId: ev.requestId });
        })().catch(() => { /* the page or request may be gone */ });
      });
      await cdp.send('Fetch.enable', { patterns: [{ urlPattern: '*', resourceType: 'Document', requestStage: 'Response' }] });
    } catch (e) {
      log(`[bot] navigation guard: redirect hops are checked where they land only (${String(e)})`);
    }
  };

  // Where a redirect landed anyway (no CDP session): a top-level frame off the list is blanked and
  // recorded. Its request has left by then; layer 2 is what stops it before it does.
  const watchLandings = (page: Page) => page.on('framenavigated', (frame) => {
    if (frame.parentFrame() !== null) return;
    let url: URL;
    try { url = new URL(frame.url()); } catch { return; }
    const verdict = checkWithoutLookup(url, policy, true);
    if (verdict.ok) return;
    refuse(verdict, true, 'a landing');
    frame.goto('about:blank').catch(() => { /* the frame may be gone */ });
  });

  for (const page of context.pages()) { await watchRedirects(page); watchLandings(page); }
  context.on('page', (page) => { void watchRedirects(page); watchLandings(page); });

  return { refusal: () => refused };
}

/** The join driver with the guard's verdict on top: when a top-level navigation was refused, the
 *  join fails with the `meeting_host_refused` reason, whatever the platform layer saw afterwards
 *  (a blank page, a navigation error). The `navigation failed` words classify it as a navigation
 *  failure in join-evidence. */
export function withNavigationRefusal(driver: JoinDriver, guard: NavigationGuard): JoinDriver {
  const refused = (): JoinResult | null => {
    const reason = guard.refusal();
    return reason ? { outcome: 'error', reason, signals: driver.lastSignals?.() } : null;
  };
  return {
    ...driver,
    async join(report) {
      let result: JoinOutcome | JoinResult;
      try {
        result = await driver.join(report);
      } catch (e) {
        const r = refused();
        if (r) return r;
        throw e;
      }
      const outcome = typeof result === 'string' ? result : result.outcome;
      return outcome === 'admitted' ? result : (refused() ?? result);
    },
  };
}
