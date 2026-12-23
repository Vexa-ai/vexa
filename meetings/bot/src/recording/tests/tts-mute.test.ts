/**
 * The bot's microphone is silenced at its sink, never at its source.
 *
 * A muted PulseAudio source delivers no frames. Google Meet then replaces the microphone button with
 * "Microphone problem", the lobby's mute click finds nothing, and the bot joins unmuted. Drives the real
 * TTS adapter against stand-ins for `pactl` and `paplay`, and reads both launchers that set the graph up.
 * Run: npx tsx src/recording/tests/tts-mute.test.ts
 */
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createTtsPlayback } from '../tts-playback.js';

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

await createTtsPlayback().play('hello');
const seen = readFileSync(calls, 'utf8').trim().split('\n');
check('speech opens the sink, plays, and mutes the sink again',
  JSON.stringify(seen) === JSON.stringify(['set-sink-mute tts_sink 0', 'played', 'set-sink-mute tts_sink 1']), JSON.stringify(seen));
server.close();
rmSync(dir, { recursive: true, force: true });

const here = path.dirname(fileURLToPath(import.meta.url));
for (const launcher of ['../../../entrypoint.sh', '../../../../shared/deploy/lite/bin/vexa-bot-launch']) {
  const text = readFileSync(path.resolve(here, launcher), 'utf8');
  check(`${path.basename(launcher)} starts with the sink muted and the microphone delivering`,
    text.includes('pactl set-sink-mute tts_sink 1') && !text.includes('set-source-mute'));
}

if (failed) { console.log(`\n❌ ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ tts-mute: the microphone is silenced at its sink only');
