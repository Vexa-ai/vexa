#!/usr/bin/env node
/**
 * read-redis-transcript reads the stream as the bot writes it: a draft and its final under one segment_id give the
 * final alone, a withdrawn segment is left out, and another meeting's entries are not read.
 *
 * Run: node meetings/shared/checks/eval/read-redis-transcript.test.mjs
 */
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const READ = join(dirname(fileURLToPath(import.meta.url)), 'src', 'read-redis-transcript.mjs');

/** One stream entry as `redis-cli XRANGE` prints it piped: id, then field and value on lines of their own. */
const entry = (n, payload) => [`1767000000000-${n}`, 'payload', JSON.stringify(payload), 'auth', 'x.y', 'sig', 'ab'].join('\n');
const segment = (segment_id, text, completed, meeting_id = 7) =>
  ({ type: 'transcription', meeting_id, native_meeting_id: 'abc', segments: [{ segment_id, text, start: 1, end: 2, completed }] });

test("a draft, its final, a withdrawn segment and another meeting's segment give the final alone", () => {
  const dump = [
    entry(0, segment('s1', 'hello wor', false)),
    entry(1, segment('s2', 'gone soon', true)),
    entry(2, segment('s1', 'hello world', true)),
    entry(3, { type: 'transcript_retract', meeting_id: 7, native_meeting_id: 'abc', segment_ids: ['s2'] }),
    entry(4, segment('s9', 'another meeting', true, 8)),
  ].join('\n');
  const run = spawnSync(process.execPath, [READ, '7'], { input: dump, encoding: 'utf8' });
  assert.equal(run.status, 0, run.stderr);
  const { segments } = JSON.parse(run.stdout);
  assert.deepEqual(segments.map((s) => [s.segment_id, s.text]), [['s1', 'hello world']]);
});
