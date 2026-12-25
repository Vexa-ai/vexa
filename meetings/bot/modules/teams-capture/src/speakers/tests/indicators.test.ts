/** An animated outline is one start and one end, whichever indicator sees it, also at the pace of a real page. */
import '../../../../../scripts/test-clock.mjs';
import { check, finish } from '../../tests/fake-dom.js';
import type { TeamsProducerObservation } from '../observations.js';
import { createTeamsSpeakers } from '../watcher.js';
import { frame, settle, makeTile, start, ofType, installDocument } from './page.js';

// ── An outline whose inline style animates produces START then END ─────────
{
  const { tile, outline } = makeTile('alpha', 'Alpha Example', { outline: true });
  const h = start([tile]);
  await settle();

  check('animation: bootstrap emits no hint (a silent assertion is not speech)', h.hints.length === 0,
    JSON.stringify(h.hints));
  check('animation: bootstrap fires no indicator', ofType(h.observations, 'indicator-fired').length === 0);

  // A ONE-OFF style change is a layout reflow, not speech. It must not fire —
  // otherwise a single resize makes every tile read as speaking at once, which
  // is worse than silence: it attributes speech to the wrong person.
  h.advance(250);
  outline!.setAttribute('style', 'height: 2px;');
  frame();
  await settle();
  check('animation: a single one-off style change is not speech',
    h.hints.length === 0 && ofType(h.observations, 'indicator-fired').length === 0,
    JSON.stringify(h.hints));

  // The voice-level bar animates: the outline's inline style keeps moving off
  // its resting value. The observer already watched `style`; now the detector does.
  h.advance(250);
  outline!.setAttribute('style', 'height: 14px; transform: scaleY(0.7);');
  frame();
  await settle();

  const fired = ofType(h.observations, 'indicator-fired') as any[];
  check('animation: START emitted', h.hints.length === 1 && h.hints[0].isEnd === false, JSON.stringify(h.hints));
  check('animation: START carries the resolved name', h.hints[0]?.name === 'Alpha Example');
  check('animation: indicator-fired names inline-style-motion',
    fired.length === 1 && fired[0].indicator === 'inline-style-motion', JSON.stringify(fired));

  // Speaking is a LEVEL, not an edge. A sample observing no change is the gap
  // BETWEEN two voice-bar updates, not the end of the turn, so the edge is held
  // for indicatorHoldMs. Reading it raw is exactly what killed the hint path:
  // the level flapped at the sampling rate and the debounce cancelled every
  // pending emit.
  h.advance(250);
  frame();
  await settle();
  check('animation: a quiet sample inside the hold does NOT end the turn',
    h.hints.length === 1, JSON.stringify(h.hints));

  // Speech stops: the hold expires, the level drops, the 200ms hysteresis
  // admits the closing transition.
  h.advance(500);
  frame();
  await settle();

  check('animation: END emitted once the hold expires',
    h.hints.length === 2 && h.hints[1].isEnd === true, JSON.stringify(h.hints));
  check('animation: END carries the same name', h.hints[1]?.name === 'Alpha Example');
  check('animation: health reports one speaking transition', h.watcher.health().transitions === 1,
    JSON.stringify(h.watcher.health()));
  h.watcher.destroy();
}

// ── A human whose name contains the configured bot name is still a human ─
{
  const { tile, outline } = makeTile('vexa-human', 'Vexa Petrova', { outline: true });
  const h = start([tile], { selfName: 'Vexa' });
  await settle();
  h.advance(250);
  outline!.setAttribute('style', 'height: 2px;');
  frame();
  await settle();
  h.advance(250);
  outline!.setAttribute('style', 'height: 14px; transform: scaleY(0.7);');
  frame();
  await settle();
  check('exact self filtering preserves a real human whose name contains the bot name',
    h.hints.length === 1 && h.hints[0]?.name === 'Vexa Petrova' && !h.hints[0]?.isEnd,
    JSON.stringify(h.hints));
  h.watcher.destroy();
}

// ── aria-state candidate, and the "not speaking" trap it must not fall into ─
{
  const { tile, outline } = makeTile('aria', 'Alpha Example', { outline: true });
  const h = start([tile]);
  await settle();

  // A label that CONTAINS "speaking" but negates it must not fire.
  h.advance(250);
  tile.setAttribute('aria-label', 'Alpha Example, not speaking');
  frame();
  await settle();
  check('aria-state: "not speaking" does not fire', h.hints.length === 0, JSON.stringify(h.hints));

  h.advance(250);
  outline!.setAttribute('aria-pressed', 'true');
  frame();
  await settle();
  const fired = ofType(h.observations, 'indicator-fired') as any[];
  check('aria-state: aria-pressed on the outline fires and is named',
    fired.length === 1 && fired[0].indicator === 'aria-state', JSON.stringify(fired));
  check('aria-state: START emitted', h.hints.length === 1 && h.hints[0].isEnd === false, JSON.stringify(h.hints));
  h.watcher.destroy();
}

// ── class-token-delta candidate — records WHICH token, bounded ────────────
{
  const { tile, outline } = makeTile('token', 'Alpha Example', { outline: true });
  const h = start([tile]);
  await settle();

  h.advance(250);
  outline!.setAttribute('class', '___speaking-1a2b');
  frame();
  await settle();
  const fired = ofType(h.observations, 'indicator-fired') as any[];
  check('class-token-delta: an added class token fires',
    fired.length === 1 && fired[0].indicator === 'class-token-delta', JSON.stringify(fired));
  check('class-token-delta: reports WHICH token, sanitized and bounded',
    fired[0]?.detail === '___speaking-1a2b', JSON.stringify(fired[0]));
  check('class-token-delta: START emitted', h.hints.length === 1 && h.hints[0].isEnd === false);

  // Removing the token is not activity — only additions count. Like every edge
  // candidate this one is held, so the turn closes when the hold expires.
  h.advance(250);
  outline!.setAttribute('class', '');
  frame();
  await settle();
  check('class-token-delta: a removed token does not end the turn inside the hold',
    h.hints.length === 1, JSON.stringify(h.hints));
  h.advance(500);
  frame();
  await settle();
  check('class-token-delta: the turn closes once the hold expires',
    h.hints.length === 2 && h.hints[1].isEnd === true, JSON.stringify(h.hints));
  check('class-token-delta: still exactly one indicator-fired',
    ofType(h.observations, 'indicator-fired').length === 1);
  h.watcher.destroy();
}

// ── REALISTIC CADENCE — the shape every other block above was blind to ────
// Every check above drives exactly ONE sample per DOM change. A real page does
// not: rAF samples at ~60fps while a voice bar updates every ~150ms, so ~8 of
// every 9 samples observe no change at all. That gap is where the hint path
// died — the level flapped, and because the 300ms debounce is longer than the
// 200ms hysteresis, each pending emit was cancelled by the opposite transition.
// Measured before the fix, here and in headless Chromium alike: transitions=3,
// indicator-fired x3, onSpeaking never called.
//
// So this block uses REAL timers, a REAL 16ms frame interval and the REAL 300ms
// debounce and wall clock. It is the only block whose failure mode matches
// production, which is why it does not get to use the injected clock.
{
  const { tile, outline } = makeTile('cadence', 'Alice Real', { outline: true });
  installDocument([tile]);
  const hints: Array<{ name: string; isEnd: boolean }> = [];
  const observations: TeamsProducerObservation[] = [];
  const logs: string[] = [];
  const frameTimer = setInterval(frame, 16);          // the ~60fps sampler
  const watcher = createTeamsSpeakers({
    selfName: 'Vexa',                                  // default debounceMs (300)
    heartbeatMs: 100_000,
    indicatorSilentMs: 600_000,
    log: (m) => logs.push(m),
    onSpeaking: (name, _id, isEnd) => hints.push({ name, isEnd }),
    onObservation: (o) => observations.push(o),
  });
  const wait = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

  await wait(700);
  for (let i = 0; i < 10; i++) {                       // voice bar: 10 updates @150ms
    outline!.setAttribute('style', `transform:scaleY(${(0.2 + i * 0.07).toFixed(2)})`);
    await wait(150);
  }
  await wait(1500);                                    // silence
  clearInterval(frameTimer);

  const starts = hints.filter((h) => !h.isEnd);
  const ends = hints.filter((h) => h.isEnd);
  check('cadence: exactly one START crossed onSpeaking', starts.length === 1, JSON.stringify(hints));
  check('cadence: exactly one END crossed onSpeaking', ends.length === 1, JSON.stringify(hints));
  check('cadence: START precedes END', hints[0]?.isEnd === false && hints[1]?.isEnd === true, JSON.stringify(hints));
  check('cadence: the hint carries the resolved name', hints.every((h) => h.name === 'Alice Real'), JSON.stringify(hints));
  check('cadence: SPEAKER_START reached the log', logs.some((l) => l.includes('SPEAKER_START')), JSON.stringify(logs.filter((l) => l.includes('SPEAKER'))));
  check('cadence: no log line carries the name', !logs.some((l) => l.includes('Alice')), JSON.stringify(logs));
  check('cadence: the turn is ONE transition, not one per bar update',
    watcher.health().transitions === 1, JSON.stringify(watcher.health()));
  check('cadence: one indicator-fired, naming inline-style-motion',
    ofType(observations, 'indicator-fired').length === 1
    && (ofType(observations, 'indicator-fired')[0] as any).indicator === 'inline-style-motion',
    JSON.stringify(ofType(observations, 'indicator-fired')));
  watcher.destroy();
}

finish('teams speakers, indicators');
