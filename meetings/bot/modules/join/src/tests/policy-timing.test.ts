/**
 * The waits and counts of the join policy, row by row: the default is the number the code had before the
 * row existed, a launch's value reaches the code that waits, and a value outside the bounds changes nothing.
 *
 * TODAY is written out on purpose, not read from the table it checks. Each `seen` runs the module's own
 * code over a stand-in page on the test clock and answers with the number the code used.
 *
 * Run: npx tsx src/tests/policy-timing.test.ts
 */
import '../../../../scripts/test-clock.mjs';
import { DEFAULT_JOIN_POLICY, JOIN_POLICY_BOUNDS, normalizeJoinPolicy } from '../policy';
import { setJoinPolicy } from '../_host';
import { resetEscalation } from '../shared/escalation';
import { startDebugView } from '../shared/debug-view';
import { passGuestLobby } from '../googlemeet/guest-lobby';
import { passSignedInLobby } from '../googlemeet/signed-in-lobby';
import { waitForLobbyCta } from '../googlemeet/lobby-wait';
import { waitForGoogleMeetingAdmission } from '../googlemeet/admission';
import { knockUntilGoogleAccepts, GoogleKnockExpiredError } from '../googlemeet/refusal';
import { checkForGoogleRejection } from '../googlemeet/rejection';
import { startGoogleRemovalMonitor } from '../googlemeet/removal';
import { googleNameInputSelectors, googleRemovalIndicators } from '../googlemeet/selectors';
import { joinMicrosoftTeams } from '../msteams/join';
import { clickContinueOnThisBrowser } from '../msteams/prejoin-ready';
import { setDisplayName } from '../msteams/prejoin-setup';
import { assertLeftPreJoin, assertTeamsJoinNowEnabled } from '../msteams/join-now';
import { waitForTeamsMeetingAdmission } from '../msteams/admission';
import { teamsLobbyTextSelector } from '../msteams/selectors';
import { joinZoomMeeting } from '../zoom/join';
import { waitForZoomMeetingAdmission } from '../zoom/admission';
import { startZoomRemovalMonitor } from '../zoom/removal';
import { snapshotZoomPreJoin } from '../zoom/prejoin-state';
import { zoomAppOnlyTexts, zoomInvalidMeetingTitle, zoomLeaveButtonSelector } from '../zoom/selectors';
import { joinJitsiMeeting } from '../jitsi/join';
import { waitForJitsiMeetingAdmission } from '../jitsi/admission';
import { startJitsiRemovalMonitor } from '../jitsi/removal';
import { jitsiHangupButtonSelectors, jitsiPostMeetingIndicators } from '../jitsi/selectors';
import { waitForNextcloudTalkMeetingAdmission } from '../nextcloudtalk/admission';
import { startNextcloudTalkRemovalMonitor } from '../nextcloudtalk/removal';

const out = console.log;
let passed = 0, failed = 0;
function check(name: string, ok: boolean, detail = '') {
  if (ok) { out(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { out(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` (${detail})` : ''}`); failed++; }
}
let logs = '';
console.log = (...a: unknown[]) => { logs += `${a.map(String).join(' ')}\n`; };

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
const elapsed = async (run: () => Promise<unknown>) => { const t = Date.now(); await run().catch(() => {}); return Date.now() - t; };
const message = async (run: () => Promise<unknown>) => { try { await run(); return ''; } catch (e) { return String((e as Error).message); } };
const number = (text: string, pattern: RegExp) => Number(pattern.exec(text)?.[1]);

interface World {
  url?: string; title?: string;
  shows?: (selector: string) => boolean;
  /** Answers page.evaluate; without it the page's function runs over an empty document. */
  evaluate?: (fn: unknown, arg: unknown) => unknown;
}
/** A page on the test clock. `waits` holds each waitForTimeout, `limits` each time limit given to a wait or a press. */
function pageOf(w: World = {}): any {
  const shows = w.shows ?? (() => false);
  const waits: number[] = [], limits: number[] = [], listeners: Record<string, (x: unknown) => void> = {};
  const limit = (o?: { timeout?: number }) => { if (o?.timeout !== undefined) limits.push(o.timeout); };
  const node = (sel: string): any => ({
    first: () => node(sel), nth: () => node(sel), and: () => node(sel),
    isVisible: async () => shows(sel), isEnabled: async () => false, count: async () => (shows(sel) ? 1 : 0),
    waitFor: async (o?: any) => { limit(o); if (!shows(sel)) throw new Error('not on the page'); },
    click: async (o?: any) => { limit(o); if (o?.timeout) throw new Error('covered'); },
    fill: async () => {}, getAttribute: async () => null, inputValue: async () => 'Vexa', innerText: async () => sel,
    textContent: async () => '', evaluateAll: async () => [], boundingBox: async () => ({ width: 300, height: 80 }),
    elementHandle: async () => ({ inputValue: async () => 'Vexa', click: async () => {} }),
  });
  const page: any = {
    waits, limits, listeners, scans: [] as number[],
    url: () => w.url ?? 'https://meet.google.com/abc-defg-hij', title: async () => w.title ?? '',
    goto: async () => {}, on: (e: string, f: any) => { listeners[e] = f; }, off: () => {}, isClosed: () => false,
    waitForTimeout: async (ms: number) => { waits.push(ms); await sleep(ms); },
    waitForSelector: async () => { throw new Error('not on the page'); },
    waitForFunction: async (_f: unknown, _a: unknown, o: any) => { limit(o); },
    screenshot: async () => {}, fill: async () => {}, keyboard: { press: async () => {}, type: async () => {} },
    mouse: { move: async () => {} }, locator: node, getByText: () => node('text'), getByRole: () => node('role'),
    evaluateHandle: async () => { page.scans.push(waits.length); throw new Error('nothing found'); },
    evaluate: async (fn: any, arg: unknown) => {
      if (w.evaluate) return w.evaluate(fn, arg);
      const g = globalThis as any, saved = g.document;
      g.document = { body: { innerText: '' }, querySelector: () => null, querySelectorAll: () => [] };
      try { return fn(arg); } finally { g.document = saved; }
    },
  };
  page.mainFrame = () => page;
  page.frames = () => [page, ...(shows('iframe[src*="recaptcha"]') ? [{ url: () => 'https://www.google.com/recaptcha/x' }] : [])];
  return page;
}
const never = () => async () => {};
const input = { click: async () => {}, fill: async () => {} } as any;
const bot = { botName: 'Vexa' } as any;

/** How long after its start a removal monitor said the bot was removed, or null after `forMs`. */
async function removedAfter(start: (page: any, done: () => void) => () => void, page: any, forMs = 400_000, then?: () => void): Promise<number | null> {
  const t = Date.now();
  let at: number | null = null;
  const stop = start(page, () => { at ??= Date.now() - t; });
  then?.();
  while (at === null && Date.now() - t < forMs) await sleep(250);
  stop();
  return at;
}
/** The first of the two numbers in question from which on `answers` says yes, and just below which it says no. */
async function threshold(values: number[], answers: (at: number) => Promise<boolean>, below = 1): Promise<number | null> {
  for (const v of [...values].sort((a, b) => a - b)) if (await answers(v)) return (await answers(v - below)) ? null : v;
  return null;
}
const GONE_FROM = 130_000;   // past the longest grace time, so only the count of reads is left

// ── Google Meet ──
async function secondRequest(openMs: number, leftMs: number): Promise<boolean> {
  let now = 0, knocks = 0;
  await knockUntilGoogleAccepts(pageOf(), openMs + leftMs, async () => {
    if (++knocks > 1) return true;
    now += openMs;
    throw new GoogleKnockExpiredError('nobody answered');
  }, () => now, { maxRequests: 2 }).catch(() => {});
  return knocks > 1;
}
// ── Zoom ──
const ZOOM = 'https://app.zoom.us/wc/70000000001/join';
const zoomShot = (own: object) => ({ url: ZOOM, title: 'Zoom', nameField: false, hold: null, text: '', ...own });
const zoomJoin = (page: any, url = ZOOM, more: object = {}) => joinZoomMeeting(page, url, 'Vexa', { ...bot, ...more } as any);
const zoomPage = (shot: object, shows?: World['shows']) => pageOf({ url: ZOOM, shows,
  evaluate: (fn) => (fn === snapshotZoomPreJoin ? zoomShot(shot) : true) });
/** The limit given to the wait for Join, the last one of the join. */
const zoomJoinLimit = async (shows?: World['shows']) => { const p = zoomPage({ nameField: true }, shows); await zoomJoin(p); return p.limits.at(-1)!; };
const captcha = (s: string) => s === 'iframe[src*="recaptcha"]';
/** The page leaves the platform `ms` after the join: is that a removal? */
const leaves = (start: any, page: () => any) => async (ms: number) => {
  const p = page();
  const go = () => { p.url = () => 'https://elsewhere.example/'; p.listeners.framenavigated(p); };
  return await removedAfter(start, p, ms + 40, () => { setTimeout(go, ms + 5); }) !== null;
};
// ── Jitsi ──
const ROOM = 'https://jitsi.example/room';
const jitsiApp = (joined: () => boolean) => (fn: any, arg: unknown) => {
  const g = globalThis as any;
  g.APP = { conference: { isJoined: joined } }; g.document = { body: { innerText: '' }, querySelector: () => null };
  try { return fn(arg); } finally { delete g.APP; delete g.document; }
};
/** A room that shows nothing of Jitsi: the join waits out all its windows, 30 s in all. */
const jitsiWindow = (usual: number) => async () => await elapsed(() => joinJitsiMeeting(pageOf({ url: ROOM }), ROOM, 'Vexa', bot)) - (30_000 - usual);
// ── Nextcloud Talk ──
const TALK = 'https://cloud.example/call/abc123';
const talk = (gone: () => boolean) => pageOf({ url: TALK, evaluate: () => ({ status: 200, data: { hasCall: !gone(), participantFlags: gone() ? 0 : 1 } }) });

const reads = (removed: number | null, everyMs: number) => (removed === null ? NaN : Math.floor(removed / everyMs) - Math.ceil(GONE_FROM / everyMs) + 1);
const after = (t: number) => { const from = Date.now(); return () => Date.now() - from >= t; };

interface Row { today: number; launch: number; seen: (values: number[]) => Promise<number | null>; near?: number }
const TODAY: Record<string, Record<string, Row>> = {
  google_meet: {
    joinButtonTimeoutMs: { today: 60000, launch: 90000, seen: async () => number(await message(() =>
      passGuestLobby(pageOf({ shows: (s) => googleNameInputSelectors.includes(s) }), 'Vexa', input, never)), /join button.* after (\d+)ms/) },
    signedInLobbySettleMs: { today: 5000, launch: 9000, seen: async () => { const p = pageOf(); await message(() => passSignedInLobby(p, p.url(), input, never)); return p.waits[0]; } },
    signedInJoinButtonTimeoutMs: { today: 30000, launch: 45000, seen: async () => number(await message(() =>
      passSignedInLobby(pageOf(), 'https://meet.google.com/abc-defg-hij', input, never)), /join CTA.* after (\d+)ms/) },
    ctaScanEveryPolls: { today: 5, launch: 9, seen: async () => { const p = pageOf(); await message(() => waitForLobbyCta(p, ['x'], 30000, 'button')); return p.scans[1] - p.scans[0]; } },
    admissionPollMs: { today: 2000, launch: 3500, seen: async () => { const p = pageOf(); await message(() => waitForGoogleMeetingAdmission(p, 100, bot)); return p.waits[0]; } },
    requestMinBudgetMs: { today: 60000, launch: 200000, seen: (v) => threshold(v, (left) => secondRequest(600000, left)) },
    requestMinOpenMs: { today: 120000, launch: 300000, seen: (v) => threshold(v, (open) => secondRequest(open, 600000)) },
    captchaSolveMs: { today: 120000, launch: 200000, seen: (v) => threshold(v, async (ms) => {
      const p = pageOf({ shows: (s) => s === 'button:has-text("Try again")' || s === 'iframe[src*="recaptcha"]' });
      return !(await checkForGoogleRejection(p, 1000)) && await checkForGoogleRejection(p, 1000 + ms);
    }) },
    removalReads: { today: 2, launch: 7, seen: async () => Math.round((await removedAfter(startGoogleRemovalMonitor, pageOf({ shows: (s) => s === googleRemovalIndicators.find((i) => /removed/i.test(i)) })))! / 1500) },
  },
  teams: {
    continueButtonTimeoutMs: { today: 10000, launch: 20000, seen: async () => { const p = pageOf(); await clickContinueOnThisBrowser(p); return p.limits[0]; } },
    prejoinReadyTimeoutMs: { today: 45000, launch: 70000, seen: async () => { logs = '';
      await joinMicrosoftTeams(pageOf({ url: 'https://teams.microsoft.com/meet/1' }), 'https://teams.microsoft.com/meet/1', 'Vexa', bot);
      return number(logs, /pre-join readiness after (\d+)ms/); } },
    nameInputTimeoutMs: { today: 5000, launch: 12000, seen: async () => { const p = pageOf(); await setDisplayName(p, 'Vexa'); return p.limits[0]; } },
    joinNowEnableTimeoutMs: { today: 10000, launch: 25000, near: 600, seen: () => { const p = pageOf(); return elapsed(() => assertTeamsJoinNowEnabled(p, p.locator('x'), 'Vexa')); } },
    joinNowRetryTimeoutMs: { today: 10000, launch: 25000, seen: async () => { const p = pageOf({ shows: (s) => /Join now/.test(s) }); await message(() => assertLeftPreJoin(p, 'Vexa')); return p.limits[0]; } },
    admissionPollMs: { today: 2000, launch: 3500, seen: async () => { const p = pageOf({ shows: (s) => s === teamsLobbyTextSelector }); await message(() => waitForTeamsMeetingAdmission(p, 100, bot)); return p.waits[0]; } },
    transitionTimeoutMs: { today: 30000, launch: 60000, near: 2100, seen: () => elapsed(() => waitForTeamsMeetingAdmission(pageOf(), 100, bot)) },
  },
  zoom: {
    hostNotStartedRetryMs: { today: 15000, launch: 40000, seen: async () => { const p = zoomPage({ title: zoomInvalidMeetingTitle }); await message(() => zoomJoin(p)); return p.waits[1]; } },
    prejoinPollMs: { today: 500, launch: 900, seen: async () => { const p = zoomPage({ nameField: true }); await zoomJoin(p); return p.waits[0]; } },
    nameInputTimeoutMs: { today: 30000, launch: 50000, near: 600, seen: () => elapsed(() => zoomJoin(zoomPage({}))) },
    portalNameInputTimeoutMs: { today: 300000, launch: 420000, near: 600, seen: () => elapsed(() => zoomJoin(zoomPage({}), 'https://meetings.example.com/room/1')) },
    appOnlySettleMs: { today: 8000, launch: 20000, near: 1100, seen: () => elapsed(() => zoomJoin(zoomPage({ text: zoomAppOnlyTexts.join(' ') }))) },
    signedOutAfterMs: { today: 8000, launch: 20000, near: 600, seen: () => elapsed(() => zoomJoin(zoomPage({ url: 'https://zoom.us/signin' }), ZOOM, { authenticated: true })) },
    joinEnableTimeoutMs: { today: 8000, launch: 20000, seen: () => zoomJoinLimit() },
    humanGateTimeoutMs: { today: 900000, launch: 300000, seen: async () => { await startDebugView(); return zoomJoinLimit(captcha); } },
    admissionPollMs: { today: 2000, launch: 3500, seen: async () => { const p = pageOf({ url: ZOOM }); await message(() => waitForZoomMeetingAdmission(p, 100, bot)); return p.waits[0]; } },
    removalMisses: { today: 3, launch: 8, seen: async () => { const gone = after(GONE_FROM);
      return reads(await removedAfter(startZoomRemovalMonitor, pageOf({ url: 'https://app.zoom.us/wc/7/meeting', title: 'Zoom', shows: (s) => s === zoomLeaveButtonSelector && !gone() })), 3000); } },
    removalGraceMs: { today: 20000, launch: 50000, seen: (v) => threshold(v, leaves(startZoomRemovalMonitor, () => pageOf({ url: 'https://app.zoom.us/wc/7/meeting', shows: (s) => s === zoomLeaveButtonSelector })), 100) },
  },
  jitsi: {
    guestEntryTimeoutMs: { today: 6000, launch: 15000, near: 1500, seen: jitsiWindow(6000) },
    prejoinTimeoutMs: { today: 15000, launch: 40000, near: 1500, seen: jitsiWindow(15000) },
    passwordPromptTimeoutMs: { today: 5000, launch: 14000, near: 1500, seen: jitsiWindow(5000) },
    admissionPollMs: { today: 2000, launch: 3500, seen: async () => { const p = pageOf({ url: ROOM }); await message(() => waitForJitsiMeetingAdmission(p, 100, bot)); return p.waits[0]; } },
    removalMisses: { today: 3, launch: 8, seen: async () => { const gone = after(GONE_FROM);
      return reads(await removedAfter(startJitsiRemovalMonitor, pageOf({ url: ROOM, shows: (s) => (gone() ? jitsiPostMeetingIndicators : jitsiHangupButtonSelectors).includes(s) })), 3000); } },
    notJoinedReads: { today: 2, launch: 6, seen: async () => { const gone = after(GONE_FROM);
      return reads(await removedAfter(startJitsiRemovalMonitor, pageOf({ url: ROOM, evaluate: jitsiApp(() => !gone()) })), 3000); } },
    removalGraceMs: { today: 20000, launch: 50000, seen: (v) => threshold(v, leaves(startJitsiRemovalMonitor, () => pageOf({ url: ROOM, evaluate: jitsiApp(() => true) })), 100) },
  },
  nextcloud_talk: {
    admissionPollMs: { today: 2000, launch: 3500, seen: async () => { const p = talk(() => true); await message(() => waitForNextcloudTalkMeetingAdmission(p, 100, bot)); return p.waits[0]; } },
    removalReads: { today: 2, launch: 7, seen: async () => reads(await removedAfter(startNextcloudTalkRemovalMonitor, talk(after(GONE_FROM))), 4000) },
    // one read every 4 s, two of them: the first at or after the grace time
    removalGraceMs: { today: 10000, launch: 30000, near: 2100, seen: async () => (await removedAfter(startNextcloudTalkRemovalMonitor, talk(() => true)))! - 4000 },
  },
};

/** The rows the module had before these, held by policy.test.ts and meeting-api's own tests. */
const EARLIER: Record<string, string[]> = {
  google_meet: ['maxKnocks', 'reknockBackoffMs', 'reknockWipe', 'maxRequests', 'selectorPollMs', 'ctaScanGraceMs', 'nameInputTimeoutMs', 'respawnPods', 'respawnDelaysMs', 'respawnWindowMs'],
  teams: ['avModalTries'], zoom: ['permissionDialogTries', 'admissionCheckTries', 'hostNotStartedMaxWaitMs'], jitsi: ['admissionCheckTries'],
};
/** [platform, the shorter, the longer]: a value of the first must stay under the second. */
const ORDERED: [string, string, string][] = [
  ['google_meet', 'admissionPollMs', 'captchaSolveMs'],
  ['google_meet', 'selectorPollMs', 'joinButtonTimeoutMs'],
  ['google_meet', 'selectorPollMs', 'signedInJoinButtonTimeoutMs'],
  ['teams', 'admissionPollMs', 'transitionTimeoutMs'],
  ['zoom', 'prejoinPollMs', 'nameInputTimeoutMs'],
  ['zoom', 'prejoinPollMs', 'portalNameInputTimeoutMs'],
  ['zoom', 'prejoinPollMs', 'appOnlySettleMs'],
  ['zoom', 'prejoinPollMs', 'signedOutAfterMs'],
  ['zoom', 'joinEnableTimeoutMs', 'humanGateTimeoutMs'],
  ['zoom', 'hostNotStartedRetryMs', 'hostNotStartedMaxWaitMs'],
];

(async () => {
  const table = JOIN_POLICY_BOUNDS as unknown as Record<string, Record<string, { default: number; min: number; max: number; under?: string }>>;
  const names = (t: Record<string, object>) => Object.entries(t).flatMap(([p, f]) => Object.keys(f).map((n) => `${p}.${n}`)).sort().join();
  const listed = Object.fromEntries(Object.keys(table).map((p) => [p, { ...Object.fromEntries((EARLIER[p] ?? []).map((n) => [n, 1])), ...TODAY[p] }]));
  check('every row of the table is held here or was there before', names(table) === names(listed), `${names(table)} / ${names(listed)}`);

  check('zoom: with a captcha and nobody who can reach the page, the wait for Join is the plain one', (await zoomJoinLimit(captcha)) === 8000);

  for (const [platform, fields] of Object.entries(TODAY)) {
    for (const [name, row] of Object.entries(fields)) {
      const where = `${platform}.${name}`, b = table[platform][name];
      const same = (a: number | null, n: number) => a !== null && Math.abs(a - n) <= (row.near ?? 0);
      const values = [row.today, row.launch];
      resetEscalation(); setJoinPolicy(undefined);
      const usual = await row.seen(values);
      check(`${where}: without a policy the code uses ${row.today}`, (DEFAULT_JOIN_POLICY as any)[platform][name] === row.today && same(usual, row.today), `${usual}`);
      resetEscalation();
      const problems = setJoinPolicy({ [platform]: { [name]: row.launch } });
      const own = await row.seen(values);
      check(`${where}: a launch's ${row.launch} reaches it`, !problems.length && same(own, row.launch), `${own} ${problems}`);
      const kept = [b.min - 1, b.max + 1, b.min + 0.5, String(row.launch), null, true].map((bad) => normalizeJoinPolicy({ [platform]: { [name]: bad } }));
      check(`${where}: outside ${b.min}..${b.max} or not a whole number → ${row.today}, and named`,
        kept.every((k) => (k.policy as any)[platform][name] === row.today && k.problems.length === 1 && k.problems[0].includes(name)));
      check(`${where}: both ends are allowed`, [b.min, b.max].every((v) => !normalizeJoinPolicy({ [platform]: { [name]: v } }).problems.length));
    }
  }
  setJoinPolicy(undefined);

  for (const [platform, short, long] of ORDERED) {
    const s = table[platform][short], l = table[platform][long];
    if (s.under !== long) {
      check(`${platform}: no allowed ${short} is over an allowed ${long}`, s.max < l.min, `${s.max} / ${l.min}`);
      continue;
    }
    const of = (values: object) => { const { policy, problems } = normalizeJoinPolicy({ [platform]: values }); const p = (policy as any)[platform]; return [p[short], p[long], problems.length].join(); };
    const both = [s.default, l.default, 1].join();
    check(`${platform}: ${short} over ${long} → the defaults of both, and named`, of({ [short]: 60000, [long]: 30000 }) === both);
    check('… and equal to it', of({ [short]: 60000, [long]: 60000 }) === both);
    check('… and a pair in order is kept', of({ [short]: 60000, [long]: 60001 }) === '60000,60001,0');
    check(`… and a ${long} given alone is kept, as before`, of({ [long]: 0 }) === [s.default, 0, 0].join());
  }
  check('every row that names another is in the list of pairs', Object.entries(table).every(([p, f]) =>
    Object.entries(f).every(([n, b]) => !b.under || ORDERED.some((o) => o.join() === [p, n, b.under].join()))));

  out(`=== summary: ${passed} passed, ${failed} failed ===`);
  process.exit(failed ? 1 : 0);
})();
