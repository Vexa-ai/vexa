/** The bytes, the signature and the proof are the contract's own vector. */
import { readFileSync } from 'node:fs';
import { connectHeaders, isProof, soundFrame } from '../wire.js';

let failed = 0;
const check = (name: string, ok: boolean, detail = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${detail}`}`);
  if (!ok) failed++;
};
const golden = (name: string) => JSON.parse(readFileSync(
  new URL(`../../../../shared/contracts/participant-audio.v1/golden/${name}`, import.meta.url), 'utf8'));

const v = golden('Vector.connection.json');
const frame = soundFrame(v.frame.stream, v.frame.sequence, v.frame.time_ms, new Float32Array(v.frame.samples));
check('a sound frame is the vector, byte for byte', frame.toString('hex') === v.frame.hex, frame.toString('hex'));
check('the signature is the vector', connectHeaders(v.secret, v.challenge, v.timestamp)['X-Vexa-Signature'] === v.signature);
check('no header carries the secret', !JSON.stringify(connectHeaders(v.secret, v.challenge, v.timestamp)).includes(v.secret));

const accept = JSON.stringify(golden('Accept.proof.json'));
check('the right proof is accepted', isProof(v.secret, v.challenge, accept));
check('a proof for another connection is refused', !isProof(v.secret, 'ff'.repeat(32), accept));
check('a proof with another secret is refused', !isProof('another-secret', v.challenge, accept));
check('our own signature sent back is no proof', !isProof(v.secret, v.challenge, JSON.stringify({ type: 'accept', proof: v.signature })));
for (const bad of ['', 'null', '[]', '{', '{"type":"accept"}', '{"type":"accept","proof":1}', '{"type":"hello"}']) {
  check(`no proof: ${bad || '(empty)'}`, !isProof(v.secret, v.challenge, bad));
}
const loud = soundFrame(1, 0, 0, new Float32Array([2, -2]));
check('a sample beyond full scale is clipped', loud.readInt16LE(16) === 32767 && loud.readInt16LE(18) === -32767);

if (failed) process.exit(1);
