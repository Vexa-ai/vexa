#!/usr/bin/env node
/**
 * launch and analyze on their failure paths: the meeting language is not taken from the shell locale, and a gateway
 * that refuses the transcript ends analyze with exit 1. Offline: a local HTTP server stands in for the API.
 *
 * Run: node meetings/shared/checks/eval/tools-fail.test.mjs
 */
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const SRC = join(dirname(fileURLToPath(import.meta.url)), 'src');

async function api(answer) {
  const bodies = [];
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => { bodies.push(body ? JSON.parse(body) : null); answer(req, res); });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  return { url: `http://127.0.0.1:${server.address().port}`, bodies, close: () => server.close() };
}

const run = (script, args, env) => new Promise((done, fail) => {
  const child = spawn(process.execPath, [join(SRC, script), ...args], { env: { PATH: process.env.PATH, ...env } });
  let out = '';
  child.stdout.on('data', (c) => { out += c; });
  child.stderr.on('data', (c) => { out += c; });
  child.on('error', fail).on('close', (code) => done({ code, out }));
});

test('launch asks for MEETING_LANGUAGE, or en; never the shell locale', async () => {
  const server = await api((_req, res) => res.writeHead(201, { 'Content-Type': 'application/json' }).end('{}'));
  try {
    const env = { VEXA_BASE: server.url, NATIVE_ID: 'room', TOK_A: 'key-a', STAGGER_S: '0', WAIT_S: '0', LANG: 'en_US.UTF-8' };
    assert.equal((await run('launch.mjs', [], env)).code, 0);
    assert.equal((await run('launch.mjs', [], { ...env, MEETING_LANGUAGE: 'ru' })).code, 0);
  } finally { server.close(); }
  assert.deepEqual(server.bodies.map((b) => b.language), ['en', 'ru']);
});

test('launch names MEETING_LANGUAGE to someone who set a language in LANG', async () => {
  const server = await api((_req, res) => res.writeHead(201, { 'Content-Type': 'application/json' }).end('{}'));
  try {
    const env = { VEXA_BASE: server.url, NATIVE_ID: 'room', TOK_A: 'key-a', STAGGER_S: '0', WAIT_S: '0', LANG: 'ru' };
    const { code, out } = await run('launch.mjs', [], env);
    assert.equal(code, 0);
    assert.match(out, /MEETING_LANGUAGE=ru/);
  } finally { server.close(); }
});

test('analyze exits 1 when the gateway refuses the transcript', async () => {
  const server = await api((_req, res) => res.writeHead(401, { 'Content-Type': 'application/json' }).end('{"detail":"missing api key"}'));
  try {
    const { code, out } = await run('analyze.mjs', ['google_meet', 'room'], { GATEWAY: server.url });
    assert.equal(code, 1, out);
    assert.match(out, /HTTP 401/);
  } finally { server.close(); }
});
