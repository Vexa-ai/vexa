#!/usr/bin/env node
/**
 * Runs every test of the package it is started in: `node run-tests.mjs <folder>…`.
 *
 * Tests are found, not listed, so a new test file cannot be left out of the run. Each `*.test.ts` is a script of its
 * own that passes or exits non-zero; `*.test.mjs` and `*.test.cjs` run under Node's test runner. TEST_JOBS sets how
 * many run at once (default 4). The output of a test is printed when it fails.
 *
 * A test that this machine cannot run, for want of a browser or a display, prints a line `⚠️ SKIP <why>`. The line is
 * shown here; with TEST_SKIP=fail, as in CI, the test fails instead.
 */
import { spawn } from 'node:child_process';
import { existsSync, readdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const TEST = /\.test\.(ts|mjs|cjs)$/;
const SKIPPED = /^\s*⚠️ SKIP.*$/gm;
const SKIP = new Set(['node_modules', 'dist', 'fixtures']);

function find(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    if (e.isDirectory()) return SKIP.has(e.name) ? [] : find(join(dir, e.name));
    return TEST.test(e.name) ? [join(dir, e.name)] : [];
  });
}

const folders = process.argv.slice(2);
if (!folders.length) { console.error('usage: run-tests.mjs <folder>…'); process.exit(2); }
const missing = folders.filter((f) => !existsSync(f));
if (missing.length) { console.error(`no such folder: ${missing.join(', ')}`); process.exit(2); }
const tests = folders.flatMap(find).sort();
if (!tests.length) { console.error(`no test found under ${folders.join(', ')}`); process.exit(1); }

/** tsx as the package itself resolves it. Only a package with TypeScript tests needs it. */
const tsx = tests.some((t) => t.endsWith('.ts'))
  ? pathToFileURL(createRequire(resolve('package.json')).resolve('tsx')).href
  : '';

function run(file) {
  const args = file.endsWith('.ts') ? ['--import', tsx, file] : ['--test', file];
  return new Promise((done) => {
    const child = spawn(process.execPath, args, { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '';
    child.stdout.on('data', (d) => { out += d; });
    child.stderr.on('data', (d) => { out += d; });
    child.on('error', (e) => done({ file, code: 1, out: String(e) }));
    child.on('close', (code, signal) => done({ file, code: code ?? 1, out: signal ? `${out}\nended by ${signal}` : out }));
  });
}

const queue = [...tests];
const failed = [];
async function worker() {
  for (let file = queue.shift(); file; file = queue.shift()) {
    const r = await run(file);
    const skipped = r.out.match(SKIPPED) ?? [];
    if (skipped.length && process.env.TEST_SKIP === 'fail') r.code ||= 1;
    if (r.code) failed.push(r);
    console.log([`${r.code ? 'FAIL' : 'ok  '} ${file}`, ...(r.code ? [] : skipped)].join('\n'));
    if (r.code || process.env.TEST_VERBOSE) console.log(r.out.trimEnd());
  }
}
const jobs = Math.max(1, Number(process.env.TEST_JOBS) || 4);
await Promise.all(Array.from({ length: Math.min(jobs, tests.length) }, worker));
console.log(`${tests.length - failed.length} of ${tests.length} test files passed`);
if (failed.length) { console.error(`failed:\n  ${failed.map((f) => f.file).join('\n  ')}`); process.exit(1); }
