/** The tape of a meeting that said no is deleted, not uploaded. Run: npx tsx src/wiring/tests/telemetry.test.ts */
import { createServer } from 'node:http';
import { mkdtempSync, readdirSync, rmSync } from 'node:fs';
import type { AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Invocation } from '../../config/index.js';
import type { RefusalGate } from '../../refusal/gate.js';
import type { CapturedFrame } from '../../orchestrator/ports.js';

const dir = mkdtempSync(join(tmpdir(), 'tape-'));
process.env.VEXA_CAPTURE_SIGNAL_DIR = dir;       // read as the recorder loads
const { wireTelemetry } = await import('../telemetry.js');

let failed = 0;
const check = (name: string, ok: boolean): void => { console.log(`  ${ok ? '✅' : '❌'} ${name}`); if (!ok) failed++; };

let uploads = 0;
const server = createServer((req, res) => { req.resume(); req.on('end', () => { uploads++; res.end('{}'); }); });
await new Promise<void>((ready) => { server.listen(0, '127.0.0.1', ready); });
const recordingUploadUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}/up`;

type Gate = Pick<RefusalGate, 'state' | 'onRefusal'>;
async function meeting(connectionId: string, saidNo?: boolean): Promise<string[]> {
  const inv = { platform: 'google_meet', connectionId, captureSignalEnabled: true, recordingUploadUrl, token: 't', meeting_id: 1 } as Invocation;
  const telemetry = wireTelemetry(inv, {}, { publish: async () => {} } as never, undefined);
  if (saidNo !== undefined) {
    const gate: Gate = { state: saidNo ? 'closed' : 'open', onRefusal: (l) => { if (saidNo) l(); return () => {}; } };
    telemetry.dropTapeUnlessOpen(gate);
  }
  telemetry.sink?.captureFrame({ t: 1, pcm: Buffer.alloc(320).toString('base64'), speaker: 'S', seq: 1, rms: 0.1 } as unknown as CapturedFrame);
  uploads = 0;
  await telemetry.close();
  return readdirSync(dir).filter((f) => f.startsWith(connectionId));
}

await meeting('kept');
check('nobody said no: the tape is uploaded', uploads > 0);
await meeting('told', false);
check('the gate is open at the end: the tape is uploaded', uploads > 0);
const left = await meeting('refused', true);
check('somebody said no: nothing is uploaded', uploads === 0);
check('and no file of the meeting is left', left.length === 0);

server.close();
rmSync(dir, { recursive: true, force: true });
process.exit(failed ? 1 : 0);
