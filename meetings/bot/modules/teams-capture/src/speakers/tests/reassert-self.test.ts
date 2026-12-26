/** Reasserting the tiles that are speaking never reports the bot's own tile, as a turn's start does not. */
import { createTurns } from '../turns.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const tiles: Record<string, any> = { self1: { id: 'self1', name: 'Vexa', element: {} }, p1: { id: 'p1', name: 'Alice', element: {} } };
const spoken: string[] = [];
let clock = 1_000_000;
const turns = createTurns({
  selfName: 'Vexa',
  participants: { byId: (id: string) => tiles[id] },
  onSpeaking: (name, _id, isEnd) => { if (!isEnd) spoken.push(name); },
  onUnresolved: () => {},
  onTransition: () => {},
  log: () => {},
  debounceMs: 0,
  now: () => clock,
});
turns.sample(tiles.self1, { isSpeaking: true, hasSignal: true });
turns.sample(tiles.p1, { isSpeaking: true, hasSignal: true });
await new Promise((r) => setTimeout(r, 10));
check('a turn start names only the other speaker', spoken.join() === 'Alice', JSON.stringify(spoken));
spoken.length = 0;
clock += 2000;
turns.reassert();
check('a reassert names only the other speaker', spoken.join() === 'Alice', JSON.stringify(spoken));
turns.clear();

if (failed) { console.error(`\n❌ teams reassert: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ teams reassert: the bot\'s own tile is never reported');
