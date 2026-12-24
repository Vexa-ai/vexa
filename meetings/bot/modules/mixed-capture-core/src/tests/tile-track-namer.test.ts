/**
 * tile-track-namer — a channel is named by the tile that renders its track, and only by that one.
 *
 * Run: npx tsx src/tile-track-namer.test.ts
 */
import { createTileTrackNamer } from '../tile-track-namer.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

// A Talk grid: each tile's <video> holds its participant's audio track (camera on or off).
const ann = { id: 'janus0' }, bob = { id: 'janus0' }, carl = { id: 'janus0' };
const tile = (track: object | null, name: string) => ({
  querySelector: (s: string) => s === 'video'
    ? { srcObject: track && { getAudioTracks: () => [track] } }
    : s === '.participant-name' ? { textContent: ` ${name} ` } : null,
});
const tiles = [tile(bob, 'Bob'), tile(ann, 'Ann'), tile(carl, '')];
const root = { querySelectorAll: (s: string) => (s === '.video-container' ? tiles : []) } as any;
const tracks: Record<number, object> = { 0: ann, 1: bob, 2: carl };
const binds: string[] = [];
const namer = createTileTrackNamer({
  tileSelector: '.video-container', nameSelector: '.participant-name', root,
  trackOf: (ch) => tracks[ch] as any,
  onBind: (ch, name) => binds.push(`${ch}=${name}`),
});

check('ch0 named by the tile rendering its track, not by tile order', namer.resolve(0) === 'Ann');
check('ch1 too, though both tracks share the id janus0', namer.resolve(1) === 'Bob');
check('a tile with no name yet leaves the channel unnamed', namer.resolve(2) === undefined);
check('a channel with no track stays unnamed', namer.resolve(9) === undefined);
tiles.length = 0;
check('a bound name holds when its tile scrolls away', namer.resolve(0) === 'Ann');
check('each bind is reported once', binds.join(',') === '0=Ann,1=Bob', binds.join(','));

if (failed) { console.error(`\n❌ tile-track-namer: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ tile-track-namer: a channel takes the name of the tile that renders its track.');
