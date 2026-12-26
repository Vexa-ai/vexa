/**
 * A Teams page with participant tiles, a clock and animation frames that move only when a test moves
 * them, and the real speaker watcher running on it.
 */
import { FakeEl, compile } from '../../tests/fake-dom.js';
import type { TeamsProducerObservation } from '../observations.js';
import { createTeamsSpeakers, type TeamsSpeakers } from '../watcher.js';

export const g = globalThis as any;
g.HTMLElement = FakeEl;
g.MutationObserver = class { observe(): void {} disconnect(): void {} };

let rafQueue: Array<() => void> = [];
g.requestAnimationFrame = (cb: () => void): number => { rafQueue.push(cb); return rafQueue.length; };
g.cancelAnimationFrame = (): void => {};
/** Drive one animation frame for every tile currently scheduled. */
export function frame(): void { const pending = rafQueue; rafQueue = []; for (const cb of pending) cb(); }
export const settle = (): Promise<void> => new Promise((r) => setTimeout(r, 5));

/** One participant tile: `[data-stream-type][data-tid="<name>"]` wrapper (Teams'
 *  stable name attribute) around an optional voice-level outline. */
export function makeTile(
  id: string,
  name: string,
  opts: { outline: boolean },
): { tile: FakeEl; stream: FakeEl; outline: FakeEl | null } {
  const outline = opts.outline
    ? new FakeEl('div', { 'data-tid': 'voice-level-stream-outline', style: 'height: 0px;' })
    : null;
  const stream = new FakeEl('div', { 'data-tid': name, 'data-stream-type': 'Video' }, outline ? [outline] : []);
  const tile = new FakeEl('div', { 'data-tid': `participant-tile-${id}`, 'data-participant-id': id }, [stream]);
  return { tile, stream, outline };
}

export function installDocument(
  tiles: FakeEl[],
  panelRows: FakeEl[] = [],
  opts: { streamWrappersOnly?: boolean; outlineAtomsOnly?: boolean } = {},
): FakeEl {
  const panel = panelRows.length ? new FakeEl('div', { 'data-tid': 'roster' }, panelRows) : null;
  const body = new FakeEl('body', {}, panel ? [...tiles, panel] : tiles);
  rafQueue = [];
  g.document = {
    body,
    querySelector: (s: string) => (s === '[role="main"]' ? body : null),
    querySelectorAll: (s: string) => {
      if (s === '[data-tid="voice-level-stream-outline"]') {
        if (opts.streamWrappersOnly) return [];
        return tiles.map((tile) => tile.matches(s) ? tile : tile.querySelector(s))
          .filter((el): el is FakeEl => !!el);
      }
      if (s === '[data-stream-type][data-tid]') {
        if (opts.outlineAtomsOnly) return [];
        return tiles.map((tile) => tile.matches(s) ? tile : tile.querySelector(s))
          .filter((el): el is FakeEl => !!el);
      }
      if (s === '[data-tid*="participant"]') {
        return opts.streamWrappersOnly || opts.outlineAtomsOnly ? [] : tiles;
      }
      if (panel && compile(s)(panel)) return [panel];
      return [];
    },
  };
  return body;
}

export interface Harness {
  watcher: TeamsSpeakers;
  hints: Array<{ name: string; id: string; isEnd: boolean }>;
  observations: TeamsProducerObservation[];
  logs: string[];
  advance: (ms: number) => void;
}
export function start(tiles: FakeEl[], overrides: Record<string, unknown> = {}): Harness {
  const {
    panelRows = [], streamWrappersOnly = false, outlineAtomsOnly = false, ...watcherOverrides
  } = overrides as {
    panelRows?: FakeEl[];
    streamWrappersOnly?: boolean;
    outlineAtomsOnly?: boolean;
  };
  installDocument(tiles, panelRows, { streamWrappersOnly, outlineAtomsOnly });
  let clock = 1_700_000_000_000;
  const hints: Array<{ name: string; id: string; isEnd: boolean }> = [];
  const observations: TeamsProducerObservation[] = [];
  const logs: string[] = [];
  const watcher = createTeamsSpeakers({
    debounceMs: 0,
    heartbeatMs: 100_000,
    indicatorSilentMs: 60_000,
    now: () => clock,
    log: (m) => logs.push(m),
    onSpeaking: (name, id, isEnd) => hints.push({ name, id, isEnd }),
    onObservation: (o) => observations.push(o),
    ...watcherOverrides,
  } as any);
  return { watcher, hints, observations, logs, advance: (ms) => { clock += ms; } };
}
export const ofType = (observations: TeamsProducerObservation[], type: string): TeamsProducerObservation[] =>
  observations.filter((o) => o.type === type);
