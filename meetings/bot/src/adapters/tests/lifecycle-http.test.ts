/**
 * L3 — lifecycle-http adapter (HTTP callback transport). OFFLINE, NO network.
 *
 * Injects a fake `fetchImpl` that records every call and asserts:
 *   • the POST hits callbackUrl with `content-type: application/json` + `authorization: Bearer
 *     <session token>`, and the body is the lifecycle.v1 event JSON verbatim;
 *   • `token` omitted → no `authorization` header, and never an `x-internal-secret`;
 *   • a transient failure (network throw + non-2xx) is RETRIED with backoff, then succeeds;
 *   • a permanent failure does NOT throw out of `emit` (the bot must not crash);
 *   • a report from inside the meeting is tried until it is taken, without holding `emit`, and in order;
 *   • the end sends what waits first, and nothing follows it.
 * Run: npx tsx src/adapters/tests/lifecycle-http.test.ts
 */
import { createHttpLifecycleSink, type FetchLike } from '../lifecycle-http.js';
import type { LifecycleEvent } from '../../config/index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

interface Recorded { url: string; method: string; headers: Record<string, string>; body: string }
const noSleep = async (): Promise<void> => {};
const forever = (): Promise<void> => new Promise(() => { /* a pause nobody cuts */ });
/** Let every promise that can settle do so. */
const settle = (): Promise<void> => new Promise((r) => setTimeout(r, 5));

/** A meeting-api that answers with `answer()` and keeps the statuses it was sent and those it took. */
function fakeApi(answer: (status: string) => number | Error) {
  const sent: string[] = [];
  const taken: string[] = [];
  const fetchImpl: FetchLike = async (_url, init) => {
    const { status } = JSON.parse(init.body) as LifecycleEvent;
    sent.push(status);
    const code = answer(status);
    if (code instanceof Error) throw code;
    if (code < 300) taken.push(status);
    return { ok: code < 300, status: code };
  };
  return { sent, taken, fetchImpl };
}
const report = (status: LifecycleEvent['status']): LifecycleEvent => ({ connection_id: 'sess-uid', status });

const EVENT: LifecycleEvent = {
  connection_id: 'sess-uid',
  status: 'completed',
  completion_reason: 'stopped',
  exit_code: 0,
};

async function main(): Promise<void> {
  // ── happy: one POST, correct url + headers + verbatim body ──
  {
    const calls: Recorded[] = [];
    const fetchImpl: FetchLike = async (url, init) => { calls.push({ url, ...init }); return { ok: true, status: 200 }; };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://meeting-api:8080/runtime/callback', token: 'SESSION-TOKEN', fetchImpl, sleep: noSleep });
    await sink.emit(EVENT);
    check('happy: exactly one POST', calls.length === 1, String(calls.length));
    check('happy: hits callbackUrl', calls[0]?.url === 'http://meeting-api:8080/runtime/callback', calls[0]?.url);
    check('happy: method POST', calls[0]?.method === 'POST', calls[0]?.method);
    check('happy: content-type json', calls[0]?.headers['content-type'] === 'application/json', JSON.stringify(calls[0]?.headers));
    check('happy: bearer session token', calls[0]?.headers.authorization === 'Bearer SESSION-TOKEN', JSON.stringify(calls[0]?.headers));
    check('happy: no x-internal-secret header', !('x-internal-secret' in (calls[0]?.headers ?? {})), JSON.stringify(calls[0]?.headers));
    check('happy: body is the lifecycle.v1 event verbatim', calls[0]?.body === JSON.stringify(EVENT), calls[0]?.body);
    check('happy: body round-trips to the event', JSON.stringify(JSON.parse(calls[0]!.body)) === JSON.stringify(EVENT));
  }

  // ── no token → no authorization header ──
  {
    const calls: Recorded[] = [];
    const fetchImpl: FetchLike = async (url, init) => { calls.push({ url, ...init }); return { ok: true, status: 204 }; };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, sleep: noSleep });
    await sink.emit(EVENT);
    check('no-secret: authorization absent', !('authorization' in (calls[0]?.headers ?? {})), JSON.stringify(calls[0]?.headers));
    check('no-secret: 204 counts as success (single attempt)', calls.length === 1, String(calls.length));
  }

  // ── transient: throw, then 500, then 200 — retried with backoff, succeeds on attempt 3 ──
  {
    const calls: Recorded[] = [];
    const sleeps: number[] = [];
    let n = 0;
    const fetchImpl: FetchLike = async (url, init) => {
      calls.push({ url, ...init });
      n++;
      if (n === 1) throw new Error('ECONNREFUSED');
      if (n === 2) return { ok: false, status: 500 };
      return { ok: true, status: 200 };
    };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, retries: 3, backoffMs: 100, sleep: async (ms) => { sleeps.push(ms); } });
    await sink.emit(EVENT);
    check('retry: three attempts before success', calls.length === 3, String(calls.length));
    check('retry: backoff was bounded + exponential (100, 200)', JSON.stringify(sleeps) === JSON.stringify([100, 200]), JSON.stringify(sleeps));
  }

  // ── permanent failure: every attempt throws → emit MUST NOT throw, stops after `retries` ──
  {
    const calls: Recorded[] = [];
    const fetchImpl: FetchLike = async (url, init) => { calls.push({ url, ...init }); throw new Error('network down'); };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, retries: 3, sleep: noSleep });
    let threw = false;
    try { await sink.emit(EVENT); } catch { threw = true; }
    check('permanent: emit did NOT throw (bot does not crash)', threw === false);
    check('permanent: gave up after exactly `retries` attempts', calls.length === 3, String(calls.length));
  }

  // ── permanent non-2xx: every attempt 503 → also swallowed, bounded attempts ──
  {
    const calls: Recorded[] = [];
    const fetchImpl: FetchLike = async (url, init) => { calls.push({ url, ...init }); return { ok: false, status: 503 }; };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, retries: 2, sleep: noSleep });
    let threw = false;
    try { await sink.emit(EVENT); } catch { threw = true; }
    check('permanent-5xx: emit did NOT throw', threw === false);
    check('permanent-5xx: bounded to `retries` attempts', calls.length === 2, String(calls.length));
  }

  // ── default horizon: the end is tried for the runtime's stop grace (30 s), with a pause that grows to
  //    10 s — a meeting-api blip of several seconds must not lose the event (hosted 07-14→07-17: the old
  //    ~0.6s horizon dropped callbacks and the reaper failed seated bots) ──
  {
    const calls: Recorded[] = [];
    const sleeps: number[] = [];
    const fetchImpl: FetchLike = async (url, init) => { calls.push({ url, ...init }); return { ok: false, status: 503 }; };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, sleep: async (ms) => { sleeps.push(ms); } });
    await sink.emit(EVENT);
    check('default horizon: tried until the 30 s budget, then given up', calls.length === 7, String(calls.length));
    check('default horizon: pauses from 500ms up to 10 s, 25.5 s in all (500,1000,2000,4000,8000,10000)',
      JSON.stringify(sleeps) === JSON.stringify([500, 1000, 2000, 4000, 8000, 10000]), JSON.stringify(sleeps));
  }

  // ── an outage of 20 s at the end: the end still arrives once meeting-api is back ──
  {
    let waited = 0;
    const calls: Recorded[] = [];
    const fetchImpl: FetchLike = async (url, init) => {
      calls.push({ url, ...init });
      if (waited < 20_000) throw new Error('fetch failed: connect ECONNREFUSED');
      return { ok: true, status: 200 };
    };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, sleep: async (ms) => { waited += ms; } });
    await sink.emit(EVENT);
    check('outage: the end was delivered after the outage', calls.length > 0 && waited >= 20_000, `${calls.length} calls, ${waited} ms`);
    check('outage: the last try was the one that landed', calls.length === 7, String(calls.length));
  }

  // ── an end that meeting-api refuses is not sent again: the same report gets the same answer ──
  for (const code of [409, 422]) {
    const calls: Recorded[] = [];
    const sleeps: number[] = [];
    const fetchImpl: FetchLike = async (url, init) => { calls.push({ url, ...init }); return { ok: false, status: code }; };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, sleep: async (ms) => { sleeps.push(ms); } });
    await sink.emit(EVENT);
    check(`refused end ${code}: sent once, no pause`, calls.length === 1 && sleeps.length === 0, `${calls.length} calls, ${sleeps.join()}`);
  }

  // ── a meeting-api that never answers: each try is cut at what is left of the budget ──
  {
    const calls: Recorded[] = [];
    const fetchImpl: FetchLike = (url, init) => new Promise((_resolve, reject) => {
      calls.push({ url, ...init });
      init.signal?.addEventListener('abort', () => reject(new Error('aborted')));
    });
    const sink = createHttpLifecycleSink({
      callbackUrl: 'http://cb', fetchImpl, sleep: noSleep, endBudgetMs: 300, endMinTryMs: 50,
    });
    const t0 = Date.now();
    // The guard keeps the process up: a try that hangs holds nothing that would.
    let guard: ReturnType<typeof setTimeout> | undefined;
    const done = await Promise.race([
      sink.emit(EVENT).then(() => 'done' as const),
      new Promise<'stuck'>((r) => { guard = setTimeout(() => r('stuck'), 3_000); }),
    ]);
    clearTimeout(guard);
    const took = Date.now() - t0;
    check('hung end: given up near the budget, not after the 30 s POST timeout', done === 'done' && took < 2_000, `${done} after ${took} ms`);
    check('hung end: one try, cut at the budget', calls.length === 1, String(calls.length));
  }

  // ── a budget given smaller is kept ──
  {
    const sleeps: number[] = [];
    const fetchImpl: FetchLike = async () => ({ ok: false, status: 503 });
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, endBudgetMs: 4_000, sleep: async (ms) => { sleeps.push(ms); } });
    await sink.emit(EVENT);
    check('budget: no pause passes a 4 s budget', JSON.stringify(sleeps) === JSON.stringify([500, 1000, 2000]), JSON.stringify(sleeps));
  }

  // ── #530 reachability gate: emitReachable reports channel reachability of the first emit ──
  const JOINING: LifecycleEvent = { connection_id: 'sess-uid', status: 'joining' };

  // healthy 200 → reachable on the FIRST attempt (fast path: near-zero added latency)
  {
    const calls: Recorded[] = [];
    const fetchImpl: FetchLike = async (url, init) => { calls.push({ url, ...init }); return { ok: true, status: 200 }; };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, sleep: noSleep });
    const verdict = await sink.emitReachable!(JOINING);
    check('reach-healthy: verdict=reachable', verdict === 'reachable', verdict);
    check('reach-healthy: single attempt (fast path, no retries)', calls.length === 1, String(calls.length));
    check('reach-healthy: posted the joining event verbatim', calls[0]?.body === JSON.stringify(JOINING), calls[0]?.body);
  }

  // 503 (control plane UP-but-broken) → reachable (either-channel rule guards over-blocking)
  {
    const calls: Recorded[] = [];
    const fetchImpl: FetchLike = async (url, init) => { calls.push({ url, ...init }); return { ok: false, status: 503 }; };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, sleep: forever });
    const verdict = await sink.emitReachable!(JOINING);
    check('reach-503: verdict=reachable (host answered → channel is up)', verdict === 'reachable', verdict);
    check('reach-503: returns on the first response (no needless retries)', calls.length <= 2, String(calls.length));
  }

  // all-attempts network error (CNI-lag signature) → unreachable, bounded to reachRetries
  {
    const calls: Recorded[] = [];
    const sleeps: number[] = [];
    const fetchImpl: FetchLike = async (url, init) => { calls.push({ url, ...init }); throw new Error('ECONNREFUSED'); };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, reachRetries: 4, reachBackoffMs: 100, sleep: async (ms) => { sleeps.push(ms); if (sleeps.length > 3) await forever(); } });
    let threw = false;
    let verdict: string | undefined;
    try { verdict = await sink.emitReachable!(JOINING); } catch { threw = true; }
    check('reach-down: did NOT throw (never crashes the bot)', threw === false);
    check('reach-down: verdict=unreachable', verdict === 'unreachable', String(verdict));
    // The fifth is the first try of the report that now waits.
    check('reach-down: bounded to reachRetries attempts', calls.length === 5, String(calls.length));
    check('reach-down: bounded exponential backoff (100,200,400)', JSON.stringify(sleeps.slice(0, 3)) === JSON.stringify([100, 200, 400]), JSON.stringify(sleeps));
  }

  // transient: network error then 200 → reachable (rides out a brief programming window)
  {
    let n = 0;
    const fetchImpl: FetchLike = async () => { n++; if (n === 1) throw new Error('EAI_AGAIN'); return { ok: true, status: 200 }; };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, reachRetries: 4, reachBackoffMs: 10, sleep: noSleep });
    const verdict = await sink.emitReachable!(JOINING);
    check('reach-transient: verdict=reachable after one retry', verdict === 'reachable' && n === 2, `${verdict}/${n}`);
  }

  // ── inside the meeting: tried until it is taken, with a growing bounded pause, and `emit` does not wait ──
  {
    let up = false;
    const api = fakeApi(() => (up ? 200 : new Error('ECONNREFUSED')));
    const sleeps: number[] = [];
    const sink = createHttpLifecycleSink({
      callbackUrl: 'http://cb', fetchImpl: api.fetchImpl,
      sleep: async (ms) => { sleeps.push(ms); if (sleeps.length === 40) up = true; await Promise.resolve(); },
    });
    await sink.emit(report('active'));
    check('active: emit returns before the report is taken', api.taken.length === 0 && api.sent.length === 1, api.sent.join());
    await settle();
    check('active: tried past an outage of 40 tries', api.taken.join() === 'active' && api.sent.length === 41, String(api.sent.length));
    check('active: the pause grows to its bound', JSON.stringify(sleeps.slice(0, 7)) === JSON.stringify([500, 1000, 2000, 4000, 8000, 10000, 10000]), sleeps.slice(0, 7).join());
  }

  // ── a POST with no answer is cut, so it cannot hold the report for ever ──
  {
    let n = 0;
    const fetchImpl: FetchLike = (_url, init) => {
      if (++n > 1) return Promise.resolve({ ok: true, status: 200 });
      return new Promise((_, reject) => { init.signal!.addEventListener('abort', () => reject(new Error('timed out'))); });
    };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, sleep: noSleep, timeoutMs: 20 });
    await sink.emit(report('active'));
    await new Promise((r) => setTimeout(r, 100));
    check('hang: the POST is cut and sent again', n === 2, String(n));
  }

  // ── a `joining` that got an error is sent before what follows it ──
  {
    let up = false;
    const api = fakeApi(() => (up ? 200 : 503));
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl: api.fetchImpl, sleep: () => settle().then(() => { up = true; }) });
    await sink.emitReachable!(JOINING);
    await sink.emit(report('awaiting_admission'));
    await sink.emit(report('active'));
    await settle(); await settle(); await settle();
    check('order: joining, awaiting_admission, active', api.taken.join() === 'joining,awaiting_admission,active', api.taken.join());
  }

  // ── refused by the state machine or the contract: not sent again, and the next one goes ──
  for (const code of [409, 422]) {
    const api = fakeApi((status) => (status === 'awaiting_admission' ? code : 200));
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl: api.fetchImpl, sleep: noSleep });
    await sink.emit(report('awaiting_admission'));
    await sink.emit(report('active'));
    await settle();
    check(`refused ${code}: sent once, the next is taken`, api.sent.join() === 'awaiting_admission,active', api.sent.join());
  }

  // ── the end cuts the pause, sends the waiting `active` first, and closes the queue ──
  {
    let up = false;
    const api = fakeApi(() => (up ? 200 : 503));
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl: api.fetchImpl, sleep: forever });
    await sink.emit(report('active'));
    await settle();
    up = true;
    await sink.emit(EVENT);
    await sink.emit(report('active'));
    await settle();
    check('end: active, then completed, then nothing', api.taken.join() === 'active,completed', api.taken.join());
  }

  // ── the end does not overtake a POST that is on its way ──
  {
    const arrived: string[] = [];
    const fetchImpl: FetchLike = async (_url, init) => {
      const { status } = JSON.parse(init.body) as LifecycleEvent;
      if (status === 'active') await settle();
      arrived.push(status);
      return { ok: true, status: 200 };
    };
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl, sleep: noSleep });
    await sink.emit(report('active'));
    await sink.emit(EVENT);
    check('end: waits for the report on its way', arrived.join() === 'active,completed', arrived.join());
  }

  // ── an older report that keeps failing does not hold back the end ──
  {
    const api = fakeApi((status) => (status === 'active' ? 500 : 200));
    const sink = createHttpLifecycleSink({ callbackUrl: 'http://cb', fetchImpl: api.fetchImpl, sleep: (ms) => (ms === 1 ? forever() : noSleep()), backoffMs: 1 });
    await sink.emit(report('active'));
    await settle();
    await sink.emit(EVENT);
    check('end: taken over an older report that fails', api.taken.join() === 'completed', api.taken.join());
  }

  if (failed) { console.error(`\n❌ lifecycle-http (L3): ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ lifecycle-http (L3): POSTs the lifecycle.v1 event verbatim with the session token, retries with bounded backoff, never throws out of emit, and emitReachable reports primary-channel reachability for the #530 gate.');
}

void main();
