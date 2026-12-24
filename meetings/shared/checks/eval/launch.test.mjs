#!/usr/bin/env node
/**
 * The launch step asks for bots that can speak: the driver voices them through /speak, and the API answers 409
 * for a bot that was started without voice_agent_enabled. Offline: a local HTTP server stands in for the API.
 *
 * Run: node meetings/shared/checks/eval/launch.test.mjs
 */
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const LAUNCH = join(dirname(fileURLToPath(import.meta.url)), 'src', 'launch.mjs');

test('every bot is requested with voice_agent_enabled', async () => {
  const requests = [];
  const api = createServer((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      requests.push({ method: req.method, url: req.url, key: req.headers['x-api-key'], body: JSON.parse(body) });
      res.writeHead(201, { 'Content-Type': 'application/json' }).end('{}');
    });
  });
  await new Promise((done) => api.listen(0, '127.0.0.1', done));
  try {
    const env = { PATH: process.env.PATH, VEXA_BASE: `http://127.0.0.1:${api.address().port}`, NATIVE_ID: 'test-room',
      TOK_A: 'key-a', TOK_B: 'key-b', STAGGER_S: '0', WAIT_S: '0' };
    const code = await new Promise((done, fail) => {
      spawn(process.execPath, [LAUNCH], { env, stdio: 'ignore' }).on('error', fail).on('exit', done);
    });
    assert.equal(code, 0);
  } finally {
    api.close();
  }
  assert.deepEqual(requests.map((r) => [r.method, r.url, r.key]), [['POST', '/bots', 'key-a'], ['POST', '/bots', 'key-b']]);
  for (const r of requests) assert.equal(r.body.voice_agent_enabled, true);
});
