/**
 * One rule says whether an answer only marks music, for every lane: Google Meet, Teams and Zoom read the same words.
 *
 * Run: npx tsx src/tests/music-marker.test.ts
 */
import assert from 'node:assert/strict';
import { isMusicMarker } from '../heard.js';

for (const marker of ['[Music]', '(music)', '(\u043c\u0443\u0437\u044b\u043a\u0430)', '[M\u00fasica]', '\u266a \u266a', '(\u97f3\u697d)']) {
  assert.equal(isMusicMarker(marker), true, marker);
}
for (const words of ['music is playing', 'we hear the music', '']) {
  assert.equal(isMusicMarker(words), false, words);
}
console.log('music-marker: ok');
