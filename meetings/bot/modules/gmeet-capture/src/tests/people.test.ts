/**
 * Whether a joining is seen on the Meet page. The People button is copied from a live call of 24 December 2026, with its
 * attributes and without its pictures; tiles and announcements have the attributes seen there.
 * Run: npx tsx src/tests/people.test.ts
 */
import { JSDOM } from 'jsdom';
import { createGmeetPeople, gmeetHeadCount, type GmeetPeopleState } from '../people.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = '') => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
const button = (count: string) => `<div jsname="ocqpFe" class="JgybGf" role="button" tabindex="0" aria-haspopup="dialog" aria-expanded="false" aria-labelledby="l">
  <div><span id="l" style="display: none;">People</span><div class="nI4yAd" jsname="nav9Xe"><div class="fdZ55">
  <span class="UTNHae" jsname="WyRtCb"></span><div class="bmKplb"><div class="egzc7c"><div class="XUyvz"><div class="fs3avc">${count}</div></div></div></div>
  <div jsname="QbKf1d" class="ns17te"><div><span class="XSfT7e" data-avatar-count="3"><div class="G9bi9d"><img></div></span></div></div></div></div></div></div>`;
const page = new JSDOM('<!doctype html><html lang="en"><body></body></html>').window.document;
(globalThis as any).document = page;
// The clock stands still but for pass(): the reader looks each time its interval is over.
let nowMs = 1_000_000;
Date.now = () => nowMs;
const looks = new Map<object, { every: number; at: number; look: () => void }>();
globalThis.setInterval = ((look: () => void, every: number) => { const id = {}; looks.set(id, { every, at: nowMs + every, look }); return id; }) as never;
globalThis.clearInterval = ((id: object) => { looks.delete(id); }) as never;
function pass(ms: number): void {
  for (const end = nowMs + ms; nowMs < end;) {
    nowMs += 50;
    for (const l of looks.values()) if (nowMs >= l.at) { l.at += l.every; l.look(); }
  }
}

/** The page with this head count, these tiles and this announcement. A chat line about a joining is no announcement. */
function show(count: string | null, ids: number[], said = ''): void {
  page.body.innerHTML = `<div aria-live="polite">${said}</div>
    <button aria-label="Chat with everyone" data-panel-id="2"><i>chat</i></button>
    <aside><div aria-live="polite">Anna: Bo joined 7</div></aside>
    ${count === null ? '' : button(count)}
    ${ids.map((id) => `<div data-participant-id="spaces/x/devices/${id}"><span class="notranslate">Guest ${id}</span></div>`).join('')}`;
}
function watch() {
  const states: GmeetPeopleState[] = [];
  const people = createGmeetPeople({ onChange: (s) => states.push(s) });
  return {
    states,
    /** What the next second of looking says: whether a joining was seen, and whether it can be. */
    look(ms = 1_000) {
      const before = states.at(-1)?.arrivals ?? 0;
      pass(ms);
      return { joined: (states.at(-1)?.arrivals ?? 0) > before, readable: states.at(-1)?.readable === true };
    },
    end: () => people.destroy(),
  };
}

show('3', [1, 2, 3]);
check('the head count is read from the button', gmeetHeadCount() === 3, gmeetHeadCount());
{
  const w = watch();
  check('the first look: it can tell', w.states.at(-1)?.readable === true, w.states);
  check('nobody comes: nothing is said', !w.look(60_000).joined && w.states.length === 1, w.states);
  show('3', [1, 2, 3, 4]);
  check('a new tile while everybody has one is somebody new, before the count says so', w.look(250).joined);
  show('4', [1, 2, 3, 4]);
  check('the count grows', w.look().joined);
  show('3', [1, 2, 3]);
  check('somebody leaves: nobody joined', !w.look().joined);
  show('4', [1, 2, 3, 5]);
  check('they come back with a new id: somebody joined', w.look().joined);
  w.end();
  show('9', [1, 2, 3, 5, 6, 7]);
  check('after the end nothing is said', !w.look().joined);
}
{ // A larger call: tiles of nine of forty.
  const tiles = [1, 2, 3, 4, 5, 6, 7, 8, 9];
  show('40', tiles);
  const w = watch();
  show('40', [1, 2, 3, 4, 5, 6, 7, 8, 21]);
  check('a tile that changes to somebody who was there all along is no joining', !w.look().joined, w.states);
  show('41', [1, 2, 3, 4, 5, 6, 7, 8, 21]);
  check('somebody without a tile joins: the count tells', w.look().joined);
  show('41', [1, 2, 3, 4, 5, 6, 7, 8, 21], 'Anna joined');
  check('one leaves and one joins at once: the announcement tells', w.look().joined);
  check('the same announcement still standing is no second joining', !w.look(5_000).joined);
  show('41', [1, 2, 3, 4, 5, 6, 7, 8, 21], 'Anna has left the meeting');
  check('somebody leaving is announced too, and is no joining', !w.look().joined);
  w.end();
}
{
  show('4', [1, 2, 3, 4]);
  const w = watch();
  show(null, [1, 2, 3, 4]);
  check('the count is gone for a moment: it can still tell', w.look(1_000).readable);
  show('4', [1, 2, 3, 4]);
  check('and is back: nobody joined', !w.look().joined && w.states.length === 1, w.states);
  show(null, [1, 2, 3, 4]);
  check('the count stays away: it cannot tell', !w.look(3_000).readable, w.states);
  show('4', [1, 2, 3, 4]);
  const back = w.look();
  check('it is back: somebody may have come unseen, so it counts as a joining', back.readable && back.joined, w.states);
  w.end();
}
{
  show('4', [1, 2, 3, 4]);
  const w = watch();
  const query = page.querySelectorAll;
  (page as any).querySelectorAll = () => { throw new Error('gone'); };
  check('looking fails: it cannot tell', !w.look().readable, w.states);
  (page as any).querySelectorAll = query;
  const back = w.look();
  check('and when it works again somebody may have come', back.readable && back.joined, w.states);
  w.end();
}
for (const [what, count] of [['more than Meet counts', '99+'], ['nothing', '']] as const) {
  show(count, [1]);
  check(`the button shows ${what}: not a number, so it cannot tell`, gmeetHeadCount() === null);
}
process.exit(failed ? 1 : 0);
