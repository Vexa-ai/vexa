/** What the watcher cannot see is counted and reported: tiles without an outline, a detector that never fires. */
import '../../../../../scripts/test-clock.mjs';
import { check, finish } from '../../tests/fake-dom.js';
import { frame, settle, makeTile, start, ofType } from './page.js';

// ── A tile found WITHOUT an outline: reported, never hinted ────────────────
{
  const observable = makeTile('with-signal', 'Alpha Example', { outline: true });
  const blind = makeTile('no-signal', 'Beta Example', { outline: false });
  const h = start([observable.tile, blind.tile]);
  await settle();

  const absent = ofType(h.observations, 'signal-absent') as any[];
  check('signal-absent: exactly one observation for the outline-less tile', absent.length === 1,
    JSON.stringify(absent));
  check('signal-absent: typed shape is exactly the contract',
    absent[0]?.type === 'signal-absent' && absent[0]?.platform === 'teams'
    && absent[0]?.signal === 'dom-outline' && absent[0]?.reason === 'outline-missing'
    && Number.isFinite(absent[0]?.tMs), JSON.stringify(absent[0]));
  check('signal-absent: carries no display name and no DOM text',
    !!absent[0] && !JSON.stringify(absent[0]).includes('Beta') && Object.keys(absent[0]).length === 5,
    JSON.stringify(absent[0]));
  check('signal-absent: logs a value-free structural fingerprint',
    h.logs.some((line) => line.includes('stream=descendant stable-root=yes'))
      && h.logs.every((line) => !line.includes('Beta Example')),
    JSON.stringify(h.logs));
  check('signal-absent: produces no hint', h.hints.length === 0, JSON.stringify(h.hints));

  // Even when the blind tile's markup churns, it stays unobservable and unhinted.
  h.advance(250);
  blind.tile.setAttribute('class', 'some-new-class');
  frame();
  await settle();
  check('signal-absent: a tile with no outline never produces a hint', h.hints.length === 0);
  check('signal-absent: one observation per tile, not one per rescan',
    ofType(h.observations, 'signal-absent').length === 1);
  h.watcher.destroy();
}

// ── indicator-silent fires when observable > 0 and nothing happens ─────────
{
  const { tile } = makeTile('quiet', 'Alpha Example', { outline: true });
  const h = start([tile], { heartbeatMs: 5 });
  await settle();
  check('indicator-silent: does not fire inside the window',
    ofType(h.observations, 'indicator-silent').length === 0);

  h.advance(61_000);                     // injected clock — no sleeping
  await new Promise((r) => setTimeout(r, 40));
  const silent = ofType(h.observations, 'indicator-silent') as any[];
  check('indicator-silent: fires once past the window', silent.length === 1, JSON.stringify(silent));
  check('indicator-silent: typed shape carries the coverage it is complaining about',
    silent[0]?.type === 'indicator-silent' && silent[0]?.platform === 'teams'
    && silent[0]?.signal === 'dom-outline' && silent[0]?.reason === 'no-speaking-transition-in-window'
    && silent[0]?.found === 1 && silent[0]?.observable === 1 && silent[0]?.windowMs === 60_000,
    JSON.stringify(silent[0]));
  check('indicator-silent: logs at WARN',
    h.logs.some((l) => l.includes('WARN indicator-silent')), JSON.stringify(h.logs));
  check('indicator-silent: never becomes a hint', h.hints.length === 0, JSON.stringify(h.hints));

  await new Promise((r) => setTimeout(r, 40));
  check('indicator-silent: one per window, not one per heartbeat',
    ofType(h.observations, 'indicator-silent').length === 1);

  h.advance(61_000);
  await new Promise((r) => setTimeout(r, 40));
  check('indicator-silent: re-fires on the next window',
    ofType(h.observations, 'indicator-silent').length === 2);
  h.watcher.destroy();
}

// ── Coverage accounting ───────────────────────────────────────────────────
{
  const tiles = [
    makeTile('a', 'Alpha Example', { outline: true }).tile,
    makeTile('b', 'Beta Example', { outline: true }).tile,
    makeTile('c', 'Gamma Example', { outline: false }).tile,
  ];
  const h = start(tiles);
  await settle();
  const health = h.watcher.health();
  check('coverage: found counts every matched tile', health.found === 3, JSON.stringify(health));
  check('coverage: observable counts only tiles carrying the outline', health.observable === 2, JSON.stringify(health));
  check('coverage: named counts observed tiles whose name resolved', health.named === 2, JSON.stringify(health));
  check('coverage: nameUnresolved is zero when both names resolve', health.nameUnresolved === 0, JSON.stringify(health));
  check('coverage: transitions starts at zero', health.transitions === 0, JSON.stringify(health));
  check('coverage: the scan line reports the absent tiles',
    h.logs.some((l) => l.includes('Scanned 3 participants, observing 2 with signal (signal-absent 1)')),
    JSON.stringify(h.logs));
  check('coverage: no coverage-low WARN at 2/3', !h.logs.some((l) => l.includes('WARN coverage-low')));
  h.watcher.destroy();
}

// ── REGRESSION — the measured production failure, pinned ──────────────────
// A live 13-minute Teams meeting: "Scanned 4 participants, observing 1
// with signal" ×127, SPEAKER_START 0, all 37 transcript rows labelled "Speaker".
// Three of four participants were invisible and the detector never fired once.
// This is what that run must look like now: still zero hints (we do not invent
// names), but the module says out loud what it cannot see.
{
  const tiles = [
    makeTile('p1', 'Alpha Example', { outline: true }).tile,
    makeTile('p2', 'Beta Example', { outline: false }).tile,
    makeTile('p3', 'Gamma Example', { outline: false }).tile,
    makeTile('p4', 'Delta Example', { outline: false }).tile,
  ];
  const h = start(tiles, { heartbeatMs: 5 });
  await settle();

  // A whole meeting's worth of frames in which nothing about the DOM changes.
  for (let i = 0; i < 20; i++) { h.advance(250); frame(); }
  await settle();

  const health = h.watcher.health();
  check('regression: coverage matches the live scan line (4 found, 1 observable)',
    health.found === 4 && health.observable === 1, JSON.stringify(health));
  check('regression: zero hints — unknown stays unknown, no name is invented',
    h.hints.length === 0, JSON.stringify(h.hints));
  check('regression: zero speaking transitions', health.transitions === 0, JSON.stringify(health));
  check('regression: three signal-absent observations, one per unobservable tile',
    ofType(h.observations, 'signal-absent').length === 3,
    JSON.stringify(ofType(h.observations, 'signal-absent')));
  check('regression: no indicator ever fired', ofType(h.observations, 'indicator-fired').length === 0);
  check('regression: coverage-low WARN at 1/4',
    h.logs.some((l) => l.includes('WARN coverage-low found=4 observable=1')), JSON.stringify(h.logs));

  h.advance(61_000);
  await new Promise((r) => setTimeout(r, 40));
  check('regression: indicator-silent fires — the module reports its own failure',
    ofType(h.observations, 'indicator-silent').length === 1,
    JSON.stringify(ofType(h.observations, 'indicator-silent')));
  check('regression: diagnostics never crossed into the hint stream', h.hints.length === 0);
  h.watcher.destroy();
}

finish('teams speakers, coverage');
