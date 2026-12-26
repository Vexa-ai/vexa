#!/usr/bin/env node
/**
 * replay sends a captured-signal file whole: its speaker-hint lines go out as active-speaker events beside the audio
 * frames. Offline: a minimal WebSocket server on the loopback address stands in for the ingest.
 *
 * Run: node meetings/shared/checks/eval/replay.test.mjs
 */
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const REPLAY = join(dirname(fileURLToPath(import.meta.url)), 'src', 'replay.mjs');

/** An ingest that says ready and keeps every message it gets, as { text } or { binary: length }. */
async function ingest() {
  const got = [];
  const server = createServer();
  server.on('upgrade', (req, socket) => {
    const accept = createHash('sha1').update(`${req.headers['sec-websocket-key']}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`).digest('base64');
    socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`);
    const ready = Buffer.from(JSON.stringify({ type: 'ready' }));
    socket.write(Buffer.concat([Buffer.from([0x81, ready.length]), ready]));
    let buf = Buffer.alloc(0);
    socket.on('data', (chunk) => {
      buf = Buffer.concat([buf, chunk]);
      for (;;) {   // client frames are masked; only the length forms of 7 and 16 bits occur here
        if (buf.length < 2) return;
        const op = buf[0] & 0x0f;
        let len = buf[1] & 0x7f, at = 2;
        if (len === 126) { if (buf.length < 4) return; len = buf.readUInt16BE(2); at = 4; }
        if (buf.length < at + 4 + len) return;
        const mask = buf.subarray(at, at + 4);
        const data = Buffer.from(buf.subarray(at + 4, at + 4 + len)).map((b, i) => b ^ mask[i % 4]);
        buf = buf.subarray(at + 4 + len);
        if (op === 1) got.push({ text: Buffer.from(data).toString('utf8') });
        if (op === 2) got.push({ binary: len });
        if (op === 8) { socket.end(Buffer.from([0x88, 0])); return; }
      }
    });
    socket.on('error', () => {});
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  return { url: `ws://127.0.0.1:${server.address().port}`, got, close: () => server.close() };
}

test('a captured-signal file with hint lines replays whole: audio frames and active-speaker events', async () => {
  const pcm = Buffer.from(new Float32Array(160).fill(0.1).buffer).toString('base64');
  const t = 1_767_000_000_000;
  const lines = [
    { type: 'captured_signal_header', v: 1, platform: 'teams', native_meeting_id: 'abc', lane: 'mixed', started_at: '2026-12-24T10:00:00.000Z' },
    { ts: t, speakerIndex: 999, pcm, pcm_len: 160, lane: 'mixed' },
    { type: 'hint', t: t + 10, name: 'Alice', lane: 'mixed' },
    { ts: t + 20, speakerIndex: 999, pcm, pcm_len: 160, lane: 'mixed' },
    { type: 'hint', t: t + 30, name: 'Alice', isEnd: true, lane: 'mixed' },
  ];
  const file = join(mkdtempSync(join(tmpdir(), 'replay-')), 'session.captured-signal.jsonl');
  writeFileSync(file, lines.map((l) => JSON.stringify(l)).join('\n') + '\n');
  const server = await ingest();
  try {
    const { code, out } = await new Promise((done) => {
      const child = spawn(process.execPath, [REPLAY, file], { env: { PATH: process.env.PATH, INGEST: server.url } });
      let out = '';
      child.stdout.on('data', (c) => { out += c; });
      child.stderr.on('data', (c) => { out += c; });
      child.on('close', (code) => done({ code, out }));
    });
    assert.equal(code, 0, out);
    assert.match(out, /recorded 2026-12-24T10:00:00.000Z/);
    assert.deepEqual(server.got.map((m) => (m.text ? JSON.parse(m.text) : m)), [
      { binary: 12 + 160 * 4 },
      { kind: 'active-speaker', speaker: 'Alice', ts: t + 10, detail: { hint: 'dom-active', isEnd: false } },
      { binary: 12 + 160 * 4 },
      { kind: 'active-speaker', speaker: 'Alice', ts: t + 30, detail: { hint: 'dom-active', isEnd: true } },
    ]);
  } finally { server.close(); }
});
