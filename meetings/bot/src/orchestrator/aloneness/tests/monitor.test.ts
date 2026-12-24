/** Deterministic proof for silence-based active-phase aloneness. */
import { DEFAULT_ALONE_SILENCE_WINDOW_MS, resolveAloneSilenceWindowMs } from '../silence-window.js';
import { type CaptureFaultIncident, captureFaultLeaveFault, createSilenceAlonenessSource } from '../monitor.js';
import { DEFAULT_STREAM_PRESENCE_STALENESS_MS, createDeafCaptureGuardAdapter, deafCaptureGuardAdapter } from '../deaf-capture-guard.js';
import { createDeafLaneMonitor, deafLaneFault } from '../deaf-lane-monitor.js';
import { createRemoteAudioActivityTap } from '../activity-tap.js';
import { rosterEmptyForMs } from '../roster.js';
import { silenceAlonenessAdapter } from '../verdict.js';
import { createSttFaultReporter } from '../../../transcription/stt-faults.js';

let failed = 0;
const check = (name: string, condition: boolean, detail = ''): void => {
  console.log(`  ${condition ? '✅' : '❌'} ${name}${condition ? '' : ` — ${detail}`}`);
  if (!condition) failed++;
};

class FakeClock {
  nowMs = 0;
  now = (): number => this.nowMs;
  advance(ms: number): void { this.nowMs += ms; }
}

class FakeScheduler {
  private callbacks = new Map<number, () => void>();
  private nextId = 1;
  readonly setInterval = (callback: () => void, _ms: number): number => {
    const id = this.nextId++;
    this.callbacks.set(id, callback);
    return id;
  };
  readonly clearInterval = (id: unknown): void => { this.callbacks.delete(id as number); };
  tick(): void { for (const callback of [...this.callbacks.values()]) callback(); }
  get activeCount(): number { return this.callbacks.size; }
}

const loudEnergy = 0.02;
const quietEnergy = 0.001;

function fixture(windowMs = 1_000, extra: {
  adapters?: Parameters<typeof createSilenceAlonenessSource>[0]['adapters'];
  onCaptureFault?: () => void;
  onCaptureFaultLeave?: (incident: CaptureFaultIncident) => void;
} = {}) {
  const clock = new FakeClock();
  const scheduler = new FakeScheduler();
  const activity = createRemoteAudioActivityTap({ now: clock.now });
  const logs: string[] = [];
  const source = createSilenceAlonenessSource({
    activity,
    windowMs,
    adapters: extra.adapters,
    onCaptureFault: extra.onCaptureFault,
    onCaptureFaultLeave: extra.onCaptureFaultLeave,
    now: clock.now,
    pollMs: 10,
    setInterval: scheduler.setInterval,
    clearInterval: scheduler.clearInterval,
    log: (m) => { logs.push(m); },
  });
  return { clock, scheduler, activity, source, logs };
}

// silence(W) fires once from the capture-ready anchor.
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  const stop = f.source.onAlone(() => fired++);
  f.clock.advance(999); f.scheduler.tick();
  check('silence before W does not fire', fired === 0);
  f.clock.advance(1); f.scheduler.tick();
  f.scheduler.tick();
  check('silence at W fires exactly once', fired === 1);
  check('exactly-once verdict stops polling', f.scheduler.activeCount === 0);
  stop();
}

// A qualifying REMOTE frame at W-epsilon resets the full window.
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  f.source.onAlone(() => fired++);
  f.clock.advance(999);
  f.activity.observeRemoteEnergy(loudEnergy);
  f.clock.advance(999); f.scheduler.tick();
  check('remote speech at W-epsilon resets the window', fired === 0);
  f.clock.advance(1); f.scheduler.tick();
  check('reset window eventually fires', fired === 1);
}

// Repeated remote speech keeps the room active.
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  f.source.onAlone(() => fired++);
  for (let i = 0; i < 4; i++) {
    f.clock.advance(750);
    f.activity.observeRemoteEnergy(loudEnergy);
    f.scheduler.tick();
  }
  check('repeated remote speech prevents leave', fired === 0);
}

// Local bot speech has no path into the REMOTE activity tap, so silence still elapses.
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  f.source.onAlone(() => fired++);
  f.clock.advance(500);
  // The bot speaks locally here; only remote capture is allowed to call observeRemoteEnergy().
  f.scheduler.tick();
  f.clock.advance(500); f.scheduler.tick();
  check('local bot speech does not reset remote silence', fired === 1);
}

// A QUIET delivered frame is still presence. Capture is the single silence oracle: the page emits
// a frame only when its PEAK clears the capture gate, and this tap sits downstream of it — so an
// arriving frame has already proven it carries audio and was transcribed on that basis. Re-judging
// it by RMS (always <= peak) could only discard real speech, letting the bot leave a meeting it
// could hear. Quiet must NOT reset-suppress.
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  f.source.onAlone(() => fired++);
  f.clock.advance(900);
  f.activity.observeRemoteEnergy(quietEnergy);
  f.clock.advance(100); f.scheduler.tick();
  check('a quiet delivered frame counts as presence (no false leave)', fired === 0);
}

// ...but digital silence is not presence: a zero-energy reading must never hold the meeting open.
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  f.source.onAlone(() => fired++);
  f.clock.advance(900);
  f.activity.observeRemoteEnergy(0);
  f.clock.advance(100); f.scheduler.tick();
  check('a zero-energy frame is silence, not presence', fired === 1);
}

// No capture readiness means no signal, not silence: fail closed forever.
{
  const f = fixture();
  let fired = 0;
  f.source.onAlone(() => fired++);
  f.clock.advance(10_000); f.scheduler.tick();
  check('absent audio tap fails closed', fired === 0);
  f.activity.ready();
  f.activity.unavailable();
  f.clock.advance(10_000); f.scheduler.tick();
  check('failed or torn-down audio tap fails closed', fired === 0);
}

// Stopping the subscription prevents a later terminal verdict.
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  const stop = f.source.onAlone(() => fired++);
  stop();
  f.clock.advance(10_000); f.scheduler.tick();
  check('stop cancels the monitor', fired === 0 && f.scheduler.activeCount === 0);
}

// The adapter seam can veto silence without changing the monitor.
{
  const clock = new FakeClock();
  const scheduler = new FakeScheduler();
  const activity = createRemoteAudioActivityTap({ now: clock.now });
  activity.ready();
  let fired = 0;
  const source = createSilenceAlonenessSource({
    activity,
    windowMs: 1_000,
    adapters: [
      { name: 'silence', evaluate: (snapshot, now, windowMs) =>
        snapshot.available && snapshot.lastRemoteAudioAt !== undefined && now - snapshot.lastRemoteAudioAt >= windowMs
          ? 'alone' : 'not-alone' },
      { name: 'presence-veto', evaluate: () => 'not-alone' },
    ],
    now: clock.now,
    setInterval: scheduler.setInterval,
    clearInterval: scheduler.clearInterval,
    log: () => {},
  });
  source.onAlone(() => fired++);
  clock.advance(10_000); scheduler.tick();
  check('a future adapter can veto the silence verdict', fired === 0);
}

// ── #1192 deaf-leave guard: connected streams delivering nothing are a BROKEN CAPTURE, not an
// empty room. Frame arrival is the silence adapter's only oracle, so a capture chain that dies
// mid-meeting looks exactly like everybody leaving — and the bot walks out of a live meeting with
// a `completed(left_alone)` on the board. The page-side stream count is the bit that separates the
// two cases; these timelines pin every branch of how it is read.

// (a) The defect itself: capture ready, two streams connected, not one frame for the whole window.
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  f.clock.advance(1_000); f.scheduler.tick(); f.scheduler.tick();
  check('connected streams + zero frames does not fire left_alone', fired === 0);
  check('capture-fault is surfaced loudly',
    f.logs.some((m) => m.includes('capture-fault suspected') && m.includes('streams=2')),
    JSON.stringify(f.logs));
  check('the guard keeps polling instead of terminating', f.scheduler.activeCount === 1);
  // ...and it stays held for one further window, then leaves rather than running to the ceiling.
  f.clock.advance(999); f.scheduler.tick();
  check('a capture-fault is held for one window after it starts', fired === 0);
  f.clock.advance(1); f.scheduler.tick(); f.scheduler.tick();
  check('a capture-fault persisting a full window converts into exactly one leave', fired === 1);
  check('the leave stops polling', f.scheduler.activeCount === 0);
}

// (b) No connected streams: the room really did empty — today's verdict, unchanged.
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(0);
  f.source.onAlone(() => fired++);
  f.clock.advance(1_000); f.scheduler.tick();
  check('zero connected streams still resolves alone', fired === 1);
}

// (c) Frames flowed and then stopped dead while the streams stayed connected — the #850 class as it
// actually appears in prod (capture works, then it does not).
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  f.clock.advance(400); f.activity.observeRemoteEnergy(loudEnergy); f.scheduler.tick();
  f.clock.advance(400); f.activity.observeRemoteEnergy(loudEnergy); f.scheduler.tick();
  f.activity.observeStreamPresence(2);      // the page keeps reporting: they are still here
  f.clock.advance(1_000); f.scheduler.tick();
  check('frames stopping mid-meeting with streams connected does not fire', fired === 0);
}

// (d) Presence never reported (the gmeet lane: per-channel capture, no mix, no `__vexaMixSeen`) —
// unknown must mean "behave exactly as before", never "assume zero".
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  f.source.onAlone(() => fired++);
  f.clock.advance(1_000); f.scheduler.tick();
  check('unknown stream presence leaves the silence verdict untouched', fired === 1);
}

// (e) True silence with the capture chain alive: frames keep ARRIVING, they just carry no energy.
// The bot can hear; the room is quiet; leaving is correct.
{
  const f = fixture();
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  for (let i = 0; i < 4; i++) {
    f.clock.advance(250);
    f.activity.observeRemoteEnergy(0);     // delivered, silent — capture is alive
    f.activity.observeStreamPresence(2);
    f.scheduler.tick();
  }
  check('zero-energy frames still arriving resolve alone (silent room, not deaf bot)', fired === 1);
}

// (f) A capture-fault that heals: once frames arrive again the guard stops objecting, and the
// meeting is back under the ordinary silence rule — up to and including leaving when the room
// really does empty afterwards.
{
  const f = fixture(1_000, { adapters: [silenceAlonenessAdapter, createDeafCaptureGuardAdapter({ stalenessMs: 500 })] });
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  f.clock.advance(900); f.activity.observeStreamPresence(2);
  f.clock.advance(100); f.scheduler.tick();
  check('fault held the verdict', fired === 0);
  f.activity.observeRemoteEnergy(loudEnergy);   // capture recovers
  f.activity.observeStreamPresence(2);
  f.clock.advance(999); f.activity.observeStreamPresence(2); f.scheduler.tick();
  check('recovered capture is not fired on early', fired === 0);
  f.clock.advance(1); f.activity.observeStreamPresence(0);   // and then everyone leaves
  f.clock.advance(501); f.scheduler.tick();                  // past the sticky-presence window
  check('a healed capture returns to the plain silence verdict', fired === 1);
}

// The Teams room that empties without being ended (#1377): the server mix stays connected, the page's
// silence gate drops every frame of it, and the roster is the only signal that separates this room
// from a deaf bot. Scan shapes are the ones a real run recorded: 4/4 named, then one unnamed surface.
{
  const full = { participants: 4, named: 4, selfSeen: false };
  const empty = { participants: 1, named: 0, selfSeen: false };
  /** A minute of meeting with sound, then `minutes` of a connected mix that delivers no frame. */
  const run = (after: typeof full | null, opts: { minutes?: number; before?: typeof full; scansStopAtMs?: number } = {}) => {
    let faults = 0;
    const f = fixture(600_000, { onCaptureFaultLeave: () => { faults++; } });
    let fired: number | null = null;
    f.activity.ready();
    f.source.onAlone(() => { fired = f.clock.now() - 60_000; });
    for (let t = 0; t < 60_000 + (opts.minutes ?? 30) * 60_000; t += 5_000) {
      f.activity.observeStreamPresence?.(1);
      const quiet = t >= 60_000;
      if (!quiet) f.activity.observeRemoteEnergy(loudEnergy);
      const scan = quiet ? after : (opts.before ?? full);
      if (scan && t < (opts.scansStopAtMs ?? Infinity)) f.activity.observeRosterScan?.(scan);
      f.scheduler.tick();
      f.clock.advance(5_000);
    }
    return { firedAfterMs: fired as number | null, faults, logs: f.logs };
  };
  const left = run(empty);
  check('#1377: an emptied room leaves at the silence window', left.firedAfterMs !== null && left.firedAfterMs <= 600_000,
    `firedAfterMs=${left.firedAfterMs}`);
  check('…without ever suspecting the capture', left.faults === 0 && !left.logs.some((l) => l.includes('capture-fault')), JSON.stringify(left.logs));
  check('…and the verdict states the roster evidence', left.logs.some((l) => /roster_empty_for_ms=\d+/.test(l)), JSON.stringify(left.logs));
  check('the bot recognised by name and nobody else is the same empty room',
    run({ participants: 0, named: 0, selfSeen: true }).firedAfterMs !== null);

  // Every other room is held for the repair attempt and one more window, and ends as a capture fault.
  const held = (name: string, r: ReturnType<typeof run>): void => check(name,
    r.firedAfterMs !== null && r.firedAfterMs > 1_100_000 && r.faults === 1
      && r.logs.some((l) => l.includes('capture-fault suspected')),
    `firedAfterMs=${r.firedAfterMs} faults=${r.faults}`);
  held('#1192 stands: people on the roster hold the meeting', run(full));
  held('one named participant left holds', run({ participants: 1, named: 1, selfSeen: false }));
  held('an unnamed surface beside the recognised bot is somebody, and holds', run({ participants: 1, named: 0, selfSeen: true }));
  held('a page showing no surface at all is unreadable, not empty', run({ participants: 0, named: 0, selfSeen: false }));
  held('no roster signal holds', run(null, { before: undefined }));
  held('a roster that never named anybody cannot report an empty room', run(empty, { before: empty }));
  held('an empty roster whose scans stopped is stale, and holds', run(empty, { scansStopAtMs: 90_000 }));
}
{
  // Emptiness is one unbroken stretch: somebody returning, or a gap in the scans, starts it over.
  const clock = new FakeClock();
  const tap = createRemoteAudioActivityTap({ now: clock.now });
  const scan = (at: number, participants: number, named: number): void => {
    clock.nowMs = at; tap.observeRosterScan?.({ participants, named, selfSeen: false });
  };
  scan(0, 2, 2); scan(5_000, 1, 0); scan(10_000, 1, 0);
  check('emptiness counts from the first empty scan', rosterEmptyForMs(tap.snapshot(), 12_000) === 7_000);
  scan(15_000, 1, 1);
  check('somebody returning ends it', rosterEmptyForMs(tap.snapshot(), 15_000) === undefined);
  scan(20_000, 1, 0); scan(60_000, 1, 0);
  check('a gap in the scans starts it over', rosterEmptyForMs(tap.snapshot(), 60_000) === 0);
  tap.ready(); tap.unavailable();
  check('a capture restart keeps what the page said about the room', rosterEmptyForMs(tap.snapshot(), 61_000) === 1_000);
  check('a scan gone stale says nothing', rosterEmptyForMs(tap.snapshot(), 60_000 + 30_001) === undefined);
  tap.observeRosterScan?.({ participants: NaN, named: 0, selfSeen: false });
  check('a nonsense scan is ignored', tap.snapshot().rosterObservedAt === 60_000);
}

// (g) The single repair attempt: one restart per subscription, never a restart loop.
{
  let restarts = 0;
  const f = fixture(1_000, { onCaptureFault: () => { restarts++; } });
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  f.clock.advance(1_000); f.scheduler.tick();
  f.clock.advance(5_000); f.scheduler.tick(); f.scheduler.tick();
  check('capture restart is attempted exactly once', restarts === 1);
  check('a fault that outlives the restart by a window leaves', fired === 1);
}

// (g2) Zero frames ever, streams connected: the bot leaves after ~2 windows (one to suspect the
// fault, one more after the repair attempt) instead of running to the maxActiveMs ceiling, and
// the leave carries the typed capture fault.
{
  const windowMs = 1_000;
  let restarts = 0;
  const incidents: CaptureFaultIncident[] = [];
  const f = fixture(windowMs, {
    onCaptureFault: () => { restarts++; },
    onCaptureFaultLeave: (i) => { incidents.push(i); },
  });
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  for (let t = 0; t < 2 * windowMs; t += 100) {
    f.clock.advance(100); f.activity.observeStreamPresence(2); f.scheduler.tick();
  }
  check('zero-frame room: the repair was attempted before the leave', restarts === 1);
  check('zero-frame room leaves after two windows', fired === 1, `fired=${fired} t=${f.clock.nowMs}`);
  check('zero-frame room: exactly one capture-fault incident is reported',
    incidents.length === 1 && incidents[0].deafForMs === windowMs
      && incidents[0].streamsConnected === 2 && incidents[0].framesDelivered === 0,
    JSON.stringify(incidents));
  check('zero-frame room: the leave is logged as a capture-fault',
    f.logs.some((m) => m.includes('capture-fault persisted after the repair attempt')), f.logs.join(' | '));
  // The typed fault lands on the terminal event as a degradation, with left_alone unchanged.
  const reporter = createSttFaultReporter(() => { /* quiet */ });
  reporter.record(captureFaultLeaveFault(incidents[0]));
  const report = reporter.report() as { stt_fault: { kinds: { kind: string; count: number }[] }; reason: string } | undefined;
  check('the capture fault is reported on the terminal event',
    !!report && report.stt_fault.kinds[0].kind === 'capture_fault' && report.reason.includes('capture_fault'),
    JSON.stringify(report));
}

// (g3) Frames resume after the repair attempt: the capture is alive again, the room is speaking,
// and the bot stays — however long the meeting runs.
{
  const windowMs = 1_000;
  let left = 0;
  let f: ReturnType<typeof fixture>;
  f = fixture(windowMs, {
    onCaptureFault: () => { f.activity.ready(); },        // the restart re-latches ready, as the page does
    onCaptureFaultLeave: () => { left++; },
  });
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  f.clock.advance(windowMs); f.scheduler.tick();          // fault suspected, restart attempted
  check('(fault suspected)', f.logs.some((m) => m.includes('capture-fault suspected')));
  for (let t = 0; t < 10 * windowMs; t += 250) {
    f.clock.advance(250);
    f.activity.observeRemoteEnergy(loudEnergy);
    f.activity.observeStreamPresence(2);
    f.scheduler.tick();
  }
  check('a room whose frames resume does not leave', fired === 0 && left === 0, `fired=${fired} left=${left}`);
}

// (g3b) A restart that re-latches ready but brings no frames: the re-latch holds the leave for
// its window, without restarting the incident clock, so the bot still leaves at ~2 windows.
{
  const windowMs = 1_000;
  const incidents: CaptureFaultIncident[] = [];
  let f: ReturnType<typeof fixture>;
  f = fixture(windowMs, {
    onCaptureFault: () => { f.activity.ready(); },
    onCaptureFaultLeave: (i) => { incidents.push(i); },
  });
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  for (let t = 0; t < 2 * windowMs - 100; t += 100) {
    f.clock.advance(100); f.activity.observeStreamPresence(2); f.scheduler.tick();
  }
  check('re-latched restart, no frames: no leave before two windows', fired === 0);
  f.clock.advance(100); f.activity.observeStreamPresence(2); f.scheduler.tick();
  check('re-latched restart, no frames: leaves at two windows', fired === 1 && incidents.length === 1,
    `fired=${fired} incidents=${JSON.stringify(incidents)}`);
}

// (g4) A healed fault resets the incident clock: a second, later fault gets its own full hold
// rather than inheriting the first one's elapsed time.
{
  const windowMs = 1_000;
  const f = fixture(windowMs);
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  f.clock.advance(windowMs); f.scheduler.tick();          // first fault begins
  f.clock.advance(500);
  f.activity.observeRemoteEnergy(loudEnergy); f.activity.observeStreamPresence(2);
  f.scheduler.tick();                                     // healed
  f.clock.advance(windowMs); f.activity.observeStreamPresence(2); f.scheduler.tick();  // second fault begins
  check('a second fault is not timed from the first', fired === 0);
  f.clock.advance(windowMs); f.activity.observeStreamPresence(2); f.scheduler.tick();
  check('…and gets its own full window before leaving', fired === 1);
}

// (g5) The ordinary alone path is untouched by the capture-fault leave: an emptied room still
// leaves after one window, without a capture-fault report.
{
  let left = 0;
  const f = fixture(1_000, { onCaptureFaultLeave: () => { left++; } });
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(0);
  f.source.onAlone(() => fired++);
  f.clock.advance(999); f.scheduler.tick();
  check('alone path: no leave before the window', fired === 0);
  f.clock.advance(1); f.scheduler.tick();
  check('alone path: leaves at exactly one window with no capture-fault report', fired === 1 && left === 0);
  check('alone path: logged as the silence verdict', f.logs.some((m) => m.startsWith('aloneness: silence verdict')));
}

// (h) Stale presence: the page stopped reporting (its rescan died). A stale bit must not be able to
// hold a bot open forever — presence ages back to unknown and the silence rule takes over.
{
  const f = fixture(1_000, { adapters: [silenceAlonenessAdapter, createDeafCaptureGuardAdapter({ stalenessMs: 2_000 })] });
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  f.clock.advance(1_500); f.scheduler.tick();
  check('a fresh presence report holds the verdict', fired === 0);
  f.clock.advance(1_000); f.scheduler.tick();   // 2.5s since the last report > 2s staleness
  check('stale presence falls back to the pre-guard behaviour', fired === 1);
}

// (i) DTX flap: a remote track mutes between talk spurts, so a rescan can sample zero while the
// participants are plainly still there. Presence is sticky over the staleness window for exactly
// this reason — one unlucky sample must not evict the bot.
{
  const f = fixture(1_000, { adapters: [silenceAlonenessAdapter, createDeafCaptureGuardAdapter({ stalenessMs: 5_000 })] });
  let fired = 0;
  f.activity.ready();
  f.activity.observeStreamPresence(2);
  f.source.onAlone(() => fired++);
  f.clock.advance(900); f.activity.observeStreamPresence(0);   // the flap
  f.clock.advance(100); f.scheduler.tick();
  check('a momentary zero inside the staleness window does not evict', fired === 0);
}

// (j) ready without a stream (#866), the row this guard must NOT break.
//
// Capture reports ready when it is attached, not when the first PCM frame arrives, so a bot alone
// from the first second can leave. The guard has to tell that room from one where streams are live
// and nothing is delivered. Both timelines call `ready()` with ZERO frames ever delivered.
{
  // Empty room: capture attached, page reports zero connected streams, nothing ever
  // arrives. The guard must ABSTAIN: the bot leaves.
  const f = fixture(1_000, { adapters: [silenceAlonenessAdapter, createDeafCaptureGuardAdapter({ stalenessMs: 5_000 })] });
  let fired = 0;
  f.activity.ready();                       // ready without a single frame
  f.activity.observeStreamPresence(0);      // an empty room reports zero, not unknown
  f.source.onAlone(() => fired++);
  f.clock.advance(1_001); f.scheduler.tick();
  check('#866: ready-with-no-frames + zero streams still resolves alone', fired === 1);
}
{
  // An occupied room, capture dead on arrival: streams connected, nothing ever
  // delivered. Without the guard this would be a `left_alone` on a live meeting —
  // which is #1192. The guard must OBJECT.
  const f = fixture(1_000, { adapters: [silenceAlonenessAdapter, createDeafCaptureGuardAdapter({ stalenessMs: 5_000 })] });
  let fired = 0;
  f.activity.ready();                       // ready without a single frame
  f.activity.observeStreamPresence(2);      // …but two remote streams are live
  f.source.onAlone(() => fired++);
  f.clock.advance(1_001); f.scheduler.tick();
  check('#1192: ready-with-no-frames + live streams withholds left_alone', fired === 0);
  check('…and says so', f.logs.some((l) => l.includes('capture-fault suspected')));
}

// The guard as a unit: it abstains ('alone' = no objection) on every branch it cannot decide, and
// only ever objects with capture-fault. Composed with the silence adapter, abstention is what makes
// every pre-existing timeline read byte-for-byte as before.
{
  const guard = createDeafCaptureGuardAdapter({ stalenessMs: 1_000 });
  const base = { available: true, lastRemoteAudioAt: 0, streamsConnected: 2, streamsObservedAt: 10_000, streamsPresentAt: 10_000 };
  check('guard abstains when capture is unavailable',
    guard.evaluate({ available: false }, 10_000, 1_000) === 'alone');
  check('guard abstains when presence was never reported',
    guard.evaluate({ available: true, lastRemoteAudioAt: 0 }, 10_000, 1_000) === 'alone');
  check('guard abstains on a stale presence report',
    guard.evaluate({ ...base, streamsObservedAt: 8_000, streamsPresentAt: 8_000 }, 10_000, 1_000) === 'alone');
  check('guard abstains while frames are arriving',
    guard.evaluate({ ...base, lastRemoteFrameAt: 9_500 }, 10_000, 1_000) === 'alone');
  check('guard objects when connected streams deliver nothing',
    guard.evaluate(base, 10_000, 1_000) === 'capture-fault');
  check('guard objects when frames stopped a full window ago',
    guard.evaluate({ ...base, lastRemoteFrameAt: 8_000 }, 10_000, 1_000) === 'capture-fault');
  check('the shipped guard defaults to a 30s presence staleness',
    deafCaptureGuardAdapter.evaluate({ ...base, streamsObservedAt: 10_000 - DEFAULT_STREAM_PRESENCE_STALENESS_MS - 1, streamsPresentAt: 0 }, 10_000, 1_000) === 'alone'
    && DEFAULT_STREAM_PRESENCE_STALENESS_MS === 30_000);
}

{
  const clock = new FakeClock();
  const tap = createRemoteAudioActivityTap({ now: clock.now });
  tap.ready();
  tap.observeRemoteEnergy(loudEnergy);
  clock.advance(30_000);
  tap.observeStreamPresence?.(1, true);
  clock.advance(570_000);
  tap.observeStreamPresence?.(1);
  const stale = tap.snapshot();
  check('quiet evidence before a stall cannot suppress repair at the silence deadline',
    deafCaptureGuardAdapter.evaluate(stale, 600_000, 600_000) === 'capture-fault');
  tap.observeStreamPresence?.(1, true);
  const fresh = tap.snapshot();
  check('recent receiver progress proves silence without advancing either PCM clock',
    deafCaptureGuardAdapter.evaluate(fresh, 600_000, 600_000) === 'alone' &&
    fresh.lastRemoteAudioAt === 0 && fresh.lastRemoteFrameAt === 0 && fresh.framesDelivered === 1);
  check('quiet evidence expires even with a long silence window',
    deafCaptureGuardAdapter.evaluate(fresh, 605_000, 600_000) === 'capture-fault');
  tap.ready();
  check('a restart clears receiver evidence', tap.snapshot().quietReceiverAt === undefined);
}

// The tap's two clocks: arrival (capture liveness) and presence (someone spoke) move independently.
{
  const clock = new FakeClock();
  const tap = createRemoteAudioActivityTap({ now: clock.now });
  tap.ready();
  clock.advance(100);
  tap.observeRemoteEnergy(0);
  check('a zero-energy frame counts as arrival, not presence',
    tap.snapshot().lastRemoteFrameAt === 100 && tap.snapshot().lastRemoteAudioAt === 0 && tap.snapshot().framesDelivered === 1);
  clock.advance(100);
  tap.observeRemoteEnergy(loudEnergy);
  check('an energetic frame moves both', tap.snapshot().lastRemoteFrameAt === 200 && tap.snapshot().lastRemoteAudioAt === 200);
  clock.advance(100);
  tap.observeStreamPresence(3);
  check('presence records count, observation time and last-present time',
    tap.snapshot().streamsConnected === 3 && tap.snapshot().streamsObservedAt === 300 && tap.snapshot().streamsPresentAt === 300);
  clock.advance(100);
  tap.observeStreamPresence(0);
  check('a zero report updates the observation time but keeps the last-present time',
    tap.snapshot().streamsConnected === 0 && tap.snapshot().streamsObservedAt === 400 && tap.snapshot().streamsPresentAt === 300);
  tap.observeStreamPresence(Number.NaN);
  check('a nonsense presence report is ignored', tap.snapshot().streamsObservedAt === 400);
  tap.unavailable();
  check('unavailable still fails closed', tap.snapshot().available === false && tap.snapshot().lastRemoteAudioAt === undefined);
  tap.ready();
  check('a capture restart re-arms frame bookkeeping but keeps what the page said about the room',
    tap.snapshot().framesDelivered === 0 && tap.snapshot().lastRemoteFrameAt === undefined
    && tap.snapshot().streamsConnected === 0 && tap.snapshot().streamsPresentAt === 300);
}

// Timeout precedence: explicit invocation > valid env > 10-minute module default.
{
  check('explicit everyoneLeftTimeout wins',
    resolveAloneSilenceWindowMs(12_345, { BOT_ALONE_SILENCE_WINDOW_MS: '23456' }) === 12_345);
  check('env override applies when invocation is absent',
    resolveAloneSilenceWindowMs(undefined, { BOT_ALONE_SILENCE_WINDOW_MS: '23456' }) === 23_456);
  check('module default is ten minutes',
    resolveAloneSilenceWindowMs(undefined, {}) === DEFAULT_ALONE_SILENCE_WINDOW_MS &&
    DEFAULT_ALONE_SILENCE_WINDOW_MS === 600_000);
  check('invalid env falls back to module default',
    resolveAloneSilenceWindowMs(undefined, { BOT_ALONE_SILENCE_WINDOW_MS: 'nope' }, () => {}) === 600_000);
}

console.log('deaf-lane guard — audio keeps arriving, no STT round-trip settles');
{
  const deafFixture = (audibleMs = 1_000) => {
    const clock = new FakeClock();
    const scheduler = new FakeScheduler();
    const activity = createRemoteAudioActivityTap({ now: clock.now });
    const logs: string[] = [];
    const incidents: Array<{ audibleMs: number; sinceSttMs: number }> = [];
    const monitor = createDeafLaneMonitor({
      activity, audibleMs, now: clock.now, pollMs: 10,
      setInterval: scheduler.setInterval, clearInterval: scheduler.clearInterval,
      log: (m) => { logs.push(m); }, onDeaf: (i) => { incidents.push(i); },
    });
    const stop = monitor.start();
    const speakFor = (ms: number): void => {
      for (let t = 0; t < ms; t += 10) { clock.advance(10); activity.observeRemoteEnergy(loudEnergy); scheduler.tick(); }
    };
    return { clock, scheduler, activity, logs, incidents, monitor, stop, speakFor };
  };

  {
    const f = deafFixture();
    f.activity.ready();
    f.speakFor(1_500);
    check('heard audio with no STT round-trip raises ONE typed incident', f.incidents.length === 1, JSON.stringify(f.incidents));
    check('the incident is loud', f.logs.some((m) => m.startsWith('DEAF LANE:')), f.logs.join(' | '));
    f.speakFor(3_000);
    check('a persisting incident is not re-reported', f.incidents.length === 1, JSON.stringify(f.incidents));
    f.monitor.noteTranscribe();
    check('a settled round-trip clears it', f.logs.some((m) => m.startsWith('DEAF LANE cleared')), f.logs.join(' | '));
    f.speakFor(500);
    check('and the count restarts from that round-trip', f.incidents.length === 1, JSON.stringify(f.incidents));
    f.stop();
    check('stop releases the poll', f.scheduler.activeCount === 0);
  }
  {
    const f = deafFixture();
    f.activity.ready();
    for (let t = 0; t < 5_000; t += 10) {
      f.clock.advance(10);
      if (t % 500 === 0) f.monitor.noteTranscribe();
      f.activity.observeRemoteEnergy(loudEnergy);
      f.scheduler.tick();
    }
    check('a lane transcribing on cadence never trips it', f.incidents.length === 0, JSON.stringify(f.incidents));
  }
  {
    const f = deafFixture();
    f.activity.ready();
    for (let t = 0; t < 5_000; t += 10) { f.clock.advance(10); f.activity.observeRemoteEnergy(0); f.scheduler.tick(); }
    check('a silent room (frames, no energy) never trips it', f.incidents.length === 0, JSON.stringify(f.incidents));
  }
  {
    const f = deafFixture();
    for (let t = 0; t < 5_000; t += 10) { f.clock.advance(10); f.activity.observeRemoteEnergy(loudEnergy); f.scheduler.tick(); }
    check('capture not ready yet never trips it', f.incidents.length === 0, JSON.stringify(f.incidents));
  }
  {
    // The incident reaches the terminal lifecycle event as a typed stt_fault (kind lane_deaf).
    const f = deafFixture();
    const faults = createSttFaultReporter(() => {});
    const monitor = createDeafLaneMonitor({
      activity: f.activity, audibleMs: 1_000, now: f.clock.now, pollMs: 10,
      setInterval: f.scheduler.setInterval, clearInterval: f.scheduler.clearInterval,
      log: () => {}, onDeaf: (i) => faults.record(deafLaneFault(i, '[COVERAGE] captured=2s loudest=0.004')),
    });
    monitor.start();
    f.activity.ready();
    f.speakFor(1_500);
    const report = faults.report() as { stt_fault?: { kinds: Array<{ kind: string; count: number; detail?: string }> }; reason?: string } | undefined;
    check('with what the lane did with the audio it heard',
      !!report?.stt_fault?.kinds[0].detail?.endsWith('; [COVERAGE] captured=2s loudest=0.004'), JSON.stringify(report));
    check('a deaf lane is carried as stt_fault kind lane_deaf',
      report?.stt_fault?.kinds.length === 1 && report.stt_fault.kinds[0].kind === 'lane_deaf' && report.stt_fault.kinds[0].count === 1,
      JSON.stringify(report));
    check('and names itself in the lifecycle reason', report?.reason === 'stt_degraded: lane_deaf×1', String(report?.reason));
  }
  {
    // watch(): the lane's transcribe, with every settled round-trip noted — the arguments, the
    // result, a fault, and the properties the lane reads off the closure all pass through.
    const f = deafFixture();
    f.activity.ready();
    const pressure = { backingOff: () => false };
    const seen: unknown[][] = [];
    let fail = false;
    const base = Object.assign(async (...args: unknown[]) => {
      seen.push(args);
      if (fail) throw Object.assign(new Error('refused'), { kind: 'unavailable' });
      return { text: 'hi' };
    }, { sttPressure: pressure });
    const watched = f.monitor.watch(base);
    check('watch keeps the closure properties (the STT back-pressure gate)', (watched as typeof base).sttPressure === pressure);
    f.speakFor(1_500);
    check('(deaf before the round-trip)', f.incidents.length === 1);
    const out = await watched(new Float32Array(1), 'prompt', { language: 'de' });
    check('watch passes every argument and the result through',
      out.text === 'hi' && seen[0][1] === 'prompt' && (seen[0][2] as { language?: string }).language === 'de', JSON.stringify(seen));
    check('a settled round-trip through watch clears the incident', f.logs.some((m) => m.startsWith('DEAF LANE cleared')), f.logs.join(' | '));
    f.speakFor(900);
    fail = true;
    let threw = false;
    try { await watched(new Float32Array(1)); } catch { threw = true; }
    f.speakFor(900);
    check('a typed STT fault still rethrows, and counts as a round-trip', threw && f.incidents.length === 1, JSON.stringify(f.incidents));
  }
}

// A remote source the transport reports as sounding is presence of its own: Teams can name the people it
// mixes while the captured PCM reads digital silence and no frame passes the page's gate.
{
  let repairs = 0;
  const f = fixture(1_000, { onCaptureFault: () => repairs++ });
  let fired = 0;
  f.activity.ready();
  f.source.onAlone(() => fired++);
  for (let t = 0; t < 5_000; t += 500) {
    f.clock.advance(500);
    f.activity.observeStreamPresence?.(1);
    f.activity.observeRemoteSource?.();
    f.scheduler.tick();
  }
  check('speaking sources hold the bot past five silent windows', fired === 0);
  check('the dead capture behind them is still reported and repaired once', repairs === 1
    && f.logs.some((m) => m.includes('capture-fault suspected')), `${repairs} | ${f.logs.join(' | ')}`);
  check('a source is not captured audio', f.activity.snapshot().firstRemoteAudioAt === undefined
    && f.activity.snapshot().lastRemoteAudioAt === 0, JSON.stringify(f.activity.snapshot()));
  f.clock.advance(999); f.scheduler.tick();
  check('(still held inside the window)', fired === 0);
  f.clock.advance(1); f.scheduler.tick();
  check('one window after the last source sounds, the bot leaves', fired === 1);
}
{
  const f = fixture();
  let fired = 0;
  f.activity.observeRemoteSource?.();
  f.source.onAlone(() => fired++);
  f.clock.advance(10_000); f.scheduler.tick();
  check('a source heard before capture is ready does not make aloneness available', fired === 0 && !f.activity.snapshot().available);
}

console.log(failed
  ? `\n❌ aloneness: ${failed} failed`
  : '\n✅ aloneness (L2): scripted remote-audio timelines prove silence, reset, fail-closed, exactly-once, and timeout precedence.');
process.exit(failed ? 1 : 0);
