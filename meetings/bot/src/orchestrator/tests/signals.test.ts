/**
 * L2 — SIGTERM/SIGINT handling (signals.ts), offline against a fake process.
 *
 * The release-eyeball incident: `docker stop -t 30` on live bots exited 137 — no graceful leave.
 * Asserts the node half of the fix:
 *   • SIGTERM triggers the orchestrator's graceful end (`stop('stopped')`) exactly once;
 *   • the force-exit watchdog fires exit(1) when the graceful path wedges — BOUNDED, never a hang
 *     that rides into the daemon's SIGKILL;
 *   • the watchdog does NOT fire when the worker finishes inside the grace (a clean leave keeps
 *     its normal exit code);
 *   • SIGINT is wired identically; release() detaches the listeners;
 *   • the grace resolver honours BOT_SIGTERM_GRACE_MS and stays under the runtime's 30s stop grace by default;
 *   • the stop is given the watchdog's deadline, so the teardown can fit the leave and the report before it.
 * No browser / redis / signals to the real process. Run: npx tsx src/orchestrator/tests/signals.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { DEFAULT_SIGTERM_GRACE_MS, installSignalHandlers, sigtermGraceMs } from '../signals.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** A fake `process`: records exit() calls, lets the test emit signals. */
class FakeProc {
  handlers = new Map<string, Array<() => void>>();
  exits: number[] = [];
  on(event: string, handler: () => void) {
    if (!this.handlers.has(event)) this.handlers.set(event, []);
    this.handlers.get(event)!.push(handler);
    return this;
  }
  off(event: string, handler: () => void) {
    const hs = this.handlers.get(event) ?? [];
    this.handlers.set(event, hs.filter((h) => h !== handler));
    return this;
  }
  emit(event: string) {
    for (const h of [...(this.handlers.get(event) ?? [])]) h();
  }
  exit(code: number) {
    this.exits.push(code);
  }
  listenerCount(event: string) {
    return (this.handlers.get(event) ?? []).length;
  }
}

const main = async () => {
  // ── SIGTERM triggers the graceful stop; a wedged worker is force-exited within the grace ──
  {
    const proc = new FakeProc();
    const stops: string[] = [];
    installSignalHandlers({
      stop: (r) => stops.push(r), graceMs: 40, proc, log: () => {},
    });
    proc.emit('SIGTERM');
    check('SIGTERM → orchestrator.stop("stopped")', stops.length === 1 && stops[0] === 'stopped',
      JSON.stringify(stops));
    check('no premature force-exit', proc.exits.length === 0, JSON.stringify(proc.exits));
    await sleep(80); // the graceful path never completes → the watchdog must bound the exit
    check('wedged leave → force exit(1) within the grace', proc.exits.length === 1 && proc.exits[0] === 1,
      JSON.stringify(proc.exits));
    proc.emit('SIGTERM');
    check('second signal is a no-op (single stop + single watchdog)', stops.length === 1 && proc.exits.length === 1);
    check('and still has a listener, so Node does not end the process on it', proc.listenerCount('SIGTERM') === 1);
  }

  // ── a leave that COMPLETES inside the grace: release() detaches, normal exit path wins ──
  {
    const proc = new FakeProc();
    let stopped = false;
    const release = installSignalHandlers({
      stop: () => { stopped = true; }, graceMs: 5_000, proc, log: () => {},
    });
    proc.emit('SIGTERM');
    check('graceful stop triggered', stopped);
    release(); // run() resolved (the orchestrator completed + flushed) — worker exits normally
    check('release() detaches listeners', ['SIGTERM', 'SIGINT', 'SIGHUP'].every((s) => proc.listenerCount(s) === 0));
    check('no force-exit for a clean leave (watchdog is unref’d & the process exits normally)',
      proc.exits.length === 0);
  }

  // ── the stop carries the watchdog's deadline ──
  {
    const proc = new FakeProc();
    const deadlines: number[] = [];
    installSignalHandlers({ stop: (_r, endBy) => deadlines.push(endBy), graceMs: 5_000, proc, log: () => {} });
    const before = Date.now();
    proc.emit('SIGTERM');
    check('stop is given the force-exit deadline', deadlines.length === 1 && deadlines[0] - before >= 5_000
      && deadlines[0] - before < 5_100, JSON.stringify({ deadlines, before }));
  }

  // ── SIGINT and SIGHUP wired identically ──
  for (const signal of ['SIGINT', 'SIGHUP']) {
    const proc = new FakeProc();
    const stops: string[] = [];
    installSignalHandlers({ stop: (r) => stops.push(r), graceMs: 5_000, proc, log: () => {} });
    proc.emit(signal);
    check(signal + ' → orchestrator.stop("stopped")', stops.length === 1 && stops[0] === 'stopped');
  }

  // ── grace resolver: env override; default bounded under the runtime's 30s stop grace ──
  check('default grace = 28s (< the 30s stop grace)', DEFAULT_SIGTERM_GRACE_MS === 28_000 && DEFAULT_SIGTERM_GRACE_MS < 30_000);
  check('BOT_SIGTERM_GRACE_MS override', sigtermGraceMs({ BOT_SIGTERM_GRACE_MS: '12000' } as never) === 12_000);
  check('bad override falls back to default', sigtermGraceMs({ BOT_SIGTERM_GRACE_MS: 'nope' } as never) === 28_000);
  check('the runtime\'s stop grace, when given, sets it 2 s under',
    sigtermGraceMs({ RUNTIME_STOP_GRACE_SEC: '20' } as never) === 18_000
      && sigtermGraceMs({ RUNTIME_STOP_GRACE_SEC: '1' } as never) === 1_000
      && sigtermGraceMs({ RUNTIME_STOP_GRACE_SEC: '20', BOT_SIGTERM_GRACE_MS: '9000' } as never) === 9_000);
  check('non-positive override falls back to default', sigtermGraceMs({ BOT_SIGTERM_GRACE_MS: '0' } as never) === 28_000);
};

main().then(() => {
  if (failed) { console.error(`\n❌ signals (L2): ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ signals (L2): SIGTERM/SIGINT trigger the graceful leave, and the force-exit watchdog bounds a wedged teardown inside the stop grace.');
});
