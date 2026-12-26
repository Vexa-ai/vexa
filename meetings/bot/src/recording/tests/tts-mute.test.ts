/**
 * The bot's microphone is muted at its sink and at its source until the bot speaks.
 *
 * With a live source Google Meet covers the lobby's buttons with a dialog; with a muted one it can hide the
 * call's microphone button, so a speaking bot opens the source first. Drives the real TTS adapter against
 * stand-ins for `pactl` and `paplay`, and reads both launchers that set the graph up.
 * Run: npx tsx src/recording/tests/tts-mute.test.ts
 */
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createTtsPlayback, setMicSourceMuted } from '../tts-playback.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : ` — ${detail}`}`);
  if (!cond) failed++;
};

const dir = mkdtempSync(path.join(tmpdir(), 'tts-mute-'));
const calls = path.join(dir, 'calls');
writeFileSync(path.join(dir, 'pactl'), `#!/bin/sh\necho "$*" >> "${calls}"\n`, { mode: 0o755 });
writeFileSync(path.join(dir, 'paplay'), `#!/bin/sh\ncat > /dev/null\necho played >> "${calls}"\n`, { mode: 0o755 });
const server = http.createServer((_req, res) => { res.end(Buffer.alloc(480)); });
await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
process.env.PATH = `${dir}:${process.env.PATH}`;
process.env.TTS_SERVICE_URL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;

setMicSourceMuted(false);
await createTtsPlayback().play('hello');
setMicSourceMuted(true);
const seen = readFileSync(calls, 'utf8').trim().split('\n');
check('speech opens the source and the sink, plays, and mutes both again',
  JSON.stringify(seen) === JSON.stringify(['set-source-mute virtual_mic 0', 'set-sink-mute tts_sink 0', 'played',
    'set-sink-mute tts_sink 1', 'set-source-mute virtual_mic 1']), JSON.stringify(seen));
server.close();
rmSync(dir, { recursive: true, force: true });

const here = path.dirname(fileURLToPath(import.meta.url));
for (const launcher of ['../../../entrypoint.sh', '../../../../shared/deploy/lite/bin/vexa-bot-launch']) {
  const text = readFileSync(path.resolve(here, launcher), 'utf8');
  check(`${path.basename(launcher)} starts with the sink and the source muted, before the worker`,
    text.includes('pactl set-sink-mute tts_sink 1')
    && text.includes('pactl set-source-mute virtual_mic 1')
    && text.indexOf('pactl set-source-mute virtual_mic 1') < text.search(/^\s*(exec )?node /m));
}

if (failed) { console.log(`\n❌ ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ tts-mute: the microphone is muted at rest and open while the bot speaks');
