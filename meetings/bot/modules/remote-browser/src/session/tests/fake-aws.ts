/** A stand-in `aws` program for PATH: it records every call and answers a listing from a file, so the real
 *  restore and upload run whole and a test reads what was asked of the store. No store, no network. */
import { chmodSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'fs';
import { join } from 'path';
import type { S3Config } from '../s3-store';
import { tempDir } from './support';

const work = tempDir();
const binDir = join(work, 'bin');
const logFile = join(work, 'aws-calls.log');
export const listingFile = join(work, 'listing.json');
export const regionFile = join(work, 'aws-regions.log');
mkdirSync(binDir, { recursive: true });

/** Install the fake `aws` on PATH. 'ok' records + answers the listing; 'fail' records + exits 1. */
export function installFakeAws(mode: 'ok' | 'fail'): void {
  const script = [
    '#!/bin/sh',
    `for a in "$@"; do printf '%s\\n' "$a" >> "${logFile}"; done`,
    `echo '--END--' >> "${logFile}"`,
    `printf '%s\\n' "\${AWS_DEFAULT_REGION-<unset>}" >> "${regionFile}"`,
    mode === 'fail' ? 'exit 1' : '',
    `if [ "$1" = "s3api" ] && [ -f "${listingFile}" ]; then cat "${listingFile}"; fi`,
    'exit 0',
  ].join('\n') + '\n';
  writeFileSync(join(binDir, 'aws'), script);
  chmodSync(join(binDir, 'aws'), 0o755);
}
export const realPath = process.env.PATH ?? '';
export const withFakePath = `${binDir}:${realPath}`;
/** Every recorded aws call, as its argv. */
export const calls = (): string[][] => {
  if (!existsSync(logFile)) return [];
  return readFileSync(logFile, 'utf8').split('--END--\n').filter((c) => c.length).map((c) => c.split('\n').filter((l) => l !== ''));
};
export const resetLog = (): void => { rmSync(logFile, { force: true }); };
/** The values that follow each `flag` in an argv. */
export const flagValues = (argv: string[], flag: string): string[] => argv.flatMap((a, i) => (a === flag ? [argv[i + 1]] : []));

export const config: S3Config = {
  userdataS3Path: 'userdata/test-identity',
  s3Endpoint: 'http://storage.test:9000',
  s3Bucket: 'vexa-test',
  s3AccessKey: 'k',
  s3SecretKey: 's',
};
export const base = 'userdata/test-identity/browser-data';
