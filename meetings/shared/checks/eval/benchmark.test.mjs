#!/usr/bin/env node
/**
 * The loss benchmark gives a recall only when it measured one: a chunk the STT refused, or a live transcript the
 * gateway refused, ends it with exit 1. Offline: local HTTP servers stand in for the STT and the gateway.
 *
 * Run: node meetings/shared/checks/eval/benchmark.test.mjs
 */
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const BENCHMARK = join(dirname(fileURLToPath(import.meta.url)), 'src', 'benchmark.mjs');
const SAID = 'alpha bravo charlie delta echo foxtrot';

/** A tape: its header, then one frame of the mixed channel (999) holding a second of quiet sound. */
function tape() {
  const frame = Buffer.alloc(12 + 16000 * 4);
  frame.writeInt32LE(999, 0);
  frame.writeDoubleLE(1_767_000_000_000, 4);
  for (let i = 0; i < 16000; i++) frame.writeFloatLE(0.01, 12 + i * 4);
  const file = join(mkdtempSync(join(tmpdir(), 'bench-')), 'tape.jsonl');
  writeFileSync(file, `${JSON.stringify({ platform: 'google_meet', native: 'abc' })}\n${JSON.stringify({ bin: true, d: frame.toString('base64') })}\n`);
  return file;
}

async function serve(answer) {
  const seen = [];
  const server = createServer((req, res) => {
    let body = '';
    req.setEncoding('latin1');
    req.on('data', (c) => { body += c; });
    req.on('end', () => { seen.push({ url: req.url, key: req.headers['x-api-key'] }); answer(req, res, body); });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  return { url: `http://127.0.0.1:${server.address().port}`, seen, close: () => server.close() };
}

const json = (res, status, body) => res.writeHead(status, { 'Content-Type': 'application/json' }).end(JSON.stringify(body));
const sttOk = (_req, res) => json(res, 200, { text: SAID, segments: [{ text: SAID, start: 0, end: 1 }] });
/** The live transcript, given only to a caller holding the key. */
const gateway = (req, res) => (req.headers['x-api-key'] === 'key-1'
  ? json(res, 200, { segments: [{ start: 1_767_000_000, text: SAID }] })
  : json(res, 401, { detail: 'missing api key' }));

function run(env) {
  return new Promise((done) => {
    const child = spawn(process.execPath, [BENCHMARK, tape()], { env: { PATH: process.env.PATH, ...env } });
    let out = '';
    child.stdout.on('data', (c) => { out += c; });
    child.stderr.on('data', (c) => { out += c; });
    child.on('close', (code) => done({ code, out }));
  });
}

test('an STT that fails every chunk ends the benchmark with exit 1, not a recall', async () => {
  const stt = await serve((_req, res) => json(res, 500, { detail: 'down' }));
  const gw = await serve(gateway);
  try {
    const { code, out } = await run({ TRANSCRIPTION_SERVICE_URL: stt.url, GATEWAY: gw.url, VEXA_API_KEY: 'key-1' });
    assert.equal(code, 1, out);
    assert.match(out, /1 of 1 chunk\(s\) failed/);
    assert.match(out, /^BENCH .* recall=n\/a inplace=n\/a /m);
  } finally { stt.close(); gw.close(); }
});

test('a gateway that refuses the transcript ends it with exit 1; with VEXA_API_KEY it is read', async () => {
  const stt = await serve(sttOk);
  const gw = await serve(gateway);
  try {
    const refused = await run({ TRANSCRIPTION_SERVICE_URL: stt.url, GATEWAY: gw.url });
    assert.equal(refused.code, 1, refused.out);
    const read = await run({ TRANSCRIPTION_SERVICE_URL: stt.url, GATEWAY: gw.url, VEXA_API_KEY: 'key-1' });
    assert.equal(read.code, 0, read.out);
    assert.match(read.out, /recall=100%/);
  } finally { stt.close(); gw.close(); }
});

test('the shell locale is not sent as the language', async () => {
  const stt = await serve((req, res, body) =>
    (/name="language"/.test(body) ? json(res, 400, { detail: 'bad language' }) : sttOk(req, res)));
  const gw = await serve(gateway);
  try {
    const { code, out } = await run({ TRANSCRIPTION_SERVICE_URL: stt.url, GATEWAY: gw.url, VEXA_API_KEY: 'key-1', LANG: 'en_US.UTF-8' });
    assert.equal(code, 0, out);
    assert.doesNotMatch(out, /STT failed/);
  } finally { stt.close(); gw.close(); }
});
