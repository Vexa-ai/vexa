/** The minute's line about the room: right numbers, `?` for what nobody reported, no name, and no part in leaving. */
import assert from 'node:assert/strict';
import { mock, test } from 'node:test';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/index.js';
import { createRoomLine, ROOM_LINE_EVERY_MS } from '../room-line.js';

test('people and marks without sound show a bot that hears nothing', () => {
  const room = createRoomLine(createRemoteAudioActivityTap());
  room.activity.ready();
  room.activity.observeRosterScan?.({ participants: 6, named: 6, selfSeen: true });
  for (let i = 0; i < 4; i++) room.activity.observeSpeakingMark?.();
  assert.equal(room.line(), '[ROOM] people=6 speaking_marks=4 tracks=? tracks_live=? frames=0 loudest_rms=0.0000');
});

test('each line starts again, and what nobody reported is unknown', () => {
  const room = createRoomLine(createRemoteAudioActivityTap());
  room.activity.ready();
  room.activity.observeStreamPresence?.(1, false, 3);
  room.activity.observeRemoteEnergy(0.02); room.activity.observeRemoteEnergy(0.1); room.activity.observeRemoteEnergy(NaN);
  assert.equal(room.line(), '[ROOM] people=? speaking_marks=0 tracks=3 tracks_live=1 frames=3 loudest_rms=0.1000');
  assert.equal(room.line(), '[ROOM] people=? speaking_marks=0 tracks=? tracks_live=? frames=0 loudest_rms=0.0000');
});

test('the record holds the same with the line listening as without', () => {
  const now = (): number => 1000;
  const alone = createRemoteAudioActivityTap({ now }), room = createRoomLine(createRemoteAudioActivityTap({ now }));
  for (const tap of [alone, room.activity]) {
    tap.ready();
    tap.observeRemoteEnergy(0.1);
    tap.observeRemoteSource?.();
    tap.observeStreamPresence?.(2, true, 4);
    tap.observeRosterScan?.({ participants: 2, named: 1, selfSeen: true });
    tap.observeSpeakingMark?.();
    tap.observeOtherSpeaking?.();
  }
  assert.deepEqual(room.activity.snapshot(), alone.snapshot());
  room.activity.unavailable(); alone.unavailable();
  assert.deepEqual(room.activity.snapshot(), alone.snapshot());
});

test('it prints once a minute, only once capture was ready, and not after the stop', () => {
  mock.timers.enable({ apis: ['setInterval'] });
  try {
    const said: string[] = [];
    const room = createRoomLine(createRemoteAudioActivityTap(), (l) => said.push(l));
    const stop = room.start();
    mock.timers.tick(ROOM_LINE_EVERY_MS);
    assert.equal(said.length, 0);
    room.activity.ready();
    mock.timers.tick(2 * ROOM_LINE_EVERY_MS);
    assert.equal(said.length, 2);
    stop();
    mock.timers.tick(ROOM_LINE_EVERY_MS);
    assert.equal(said.length, 2);
  } finally { mock.timers.reset(); }
});
